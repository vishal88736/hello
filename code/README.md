# Campaign Agent — HackerRank Orchestrate December 2026

An LLM/VLM agent that recommends, for each of the 500 scored marketing requests,
which ads to fund, in which scopes, for how much — plus unallocated budget,
decision metrics, creative recommendations, A/B comparison findings or test
proposals, evidence citations, and a rationale. A deterministic tool layer does
all filtering/arithmetic/cap checks; the LLM plans and writes, a hard validator
checks, and an automated evaluator then audits every trace.

**Read `SPEC.md` first** — it is the verified contract for this codebase (input
schemas, output JSON keys, as-of/null-vs-zero/cap/budget rules, file inventory,
Phase 2–4 addenda). Nothing in the code hardcodes case IDs or test labels.

## Setup

Requirements:

- Python **3.11+**, standard library only (no `pip install` needed;
  `requirements.txt` is intentionally comment-only).
- `ffmpeg` / `ffprobe` on PATH (used to extract video frames for inspection;
  without them video inspection degrades to segment-metric text only).
- One configured LLM backend (see table below). The agent, creative inspector,
  and evaluator judge all go through the same client (`llm_client.py`).

| Backend (`--backend`) | Configuration |
| --- | --- |
| `antigravity-cli` (used for the first 272 production cases) | Google Antigravity CLI (`agy`) signed in interactively (`agy` in a terminal); model `gemini-4-hydrogen-low` by default (`ANTIGRAVITY_MODEL` overrides; `AGY_EFFORT` optional) |
| `codex-cli` (used for the remaining 228 production cases and as judge) | OpenAI Codex CLI signed in; model = your Codex config default (`-m` via `LLM_MODEL`); `CODEX_REASONING_EFFORT=low` was used for cost |
| `opencode-cli` | OpenCode CLI with a configured model (`LLM_MODEL`, default `opencode/muse-ember-1.1-free`) |
| `http` | Decoupled OpenAI-compatible APIs (Groq, OpenRouter, Cerebras, OpenAI, local Ollama). Text: `LLM_BASE_URL` (default `https://api.groq.com/openai/v1`), `LLM_API_KEY` -> `GROQ_API_KEY` -> `OPENAI_API_KEY`, `LLM_MODEL` (default `openai/gpt-oss-120b`), optional `LLM_FALLBACK_MODELS`. Vision: `VLM_BASE_URL` (fallback `LLM_BASE_URL`), `VLM_API_KEY` (fallback `LLM_API_KEY` -> `GROQ_API_KEY` -> `OPENAI_API_KEY`), `VLM_MODEL` (default `qwen/qwen3.8-27b`), optional `VLM_FALLBACK_MODELS`. Also serves local Ollama (`http://localhost:11434/v1`, `gemma4:e4b`). |

`VLM_MAX_IMAGES` caps images per creative-inspection call (default `3`, matching Groq `qwen/qwen3.8-27b`).
No credentials are stored in this repo; keep keys in your environment only.

The dataset is **not** in `code.zip` (per `SUBMISSION.md`); reproduction places
this `code/` directory alongside the supplied `dataset/` at the repo root.
To evaluate an unseen dataset, pass `--input <requests.csv> --dataset-dir <dir>`
on `code/main.py` (and `--requests <requests.csv> --dataset-dir <dir>` on `code/evaluator.py`).

## Reproduce `output.csv` (500 cases)

```bash
# from the repository root, with a backend signed in / configured:
CODEX_REASONING_EFFORT=low python3 code/main.py --workers 4 --backend antigravity-cli
# if that provider's quota is exhausted mid-run, resume the remainder on another backend:
CODEX_REASONING_EFFORT=low python3 code/main.py --workers 4 --backend codex-cli
```

- Defaults: input `dataset/marketing_requests.csv`, output `output.csv` (repo
  root), traces `code/traces/<case_id>.json`, creative cache
  `code/.cache/creative_inspections/`.
- **Checkpoint/resume is on by default:** progress is atomically rewritten after
  every case; re-running resumes from existing rows. Use `--no-resume` for a
  clean rerun, `--limit N` for a smoke subset, `--input/--output/--traces-dir/
  --cache-dir/--max-retries/--model/--vlm-model` as needed (`--help` for all).
- Never edit `output.csv` by hand; fix code/prompt and resume/rerun.

Strictly verify the generated file:

```bash
python3 code/tests/verify_output.py
# checks: exact header vs dataset/output.csv, 500 case_ids (no dup/missing),
# UTF-8 + LF only, single-line compact canonical JSON arrays, no NaN/Infinity,
# and 500/500 validate_plan passes. Exit code 1 on any failure.
```

## Reproduce the evaluation reports

```bash
CODEX_REASONING_EFFORT=low python3 code/evaluator.py --workers 6 --judge-mode all --backend codex-cli
```

Defaults audit the scored run (`dataset/marketing_requests.csv` + root
`output.csv` + `code/traces/`) and write `code/evaluation/evaluation.md`
(aggregate pass rates, failure taxonomy, worst/edge-case audits, actionable
findings, and **one verdict row per scored case**) and
`code/evaluation/usage_report.md` (per-model calls/tokens/latency, cache hit
rates, retry rates, flag-configurable price assumptions). Judge results are
disk-cached by plan hash in `code/.cache/judge/` (delete to force fresh judging).
`--judge-mode failures` judges only deterministic warn/fail cases;
`--judge-mode off` is deterministic-only.

Offline tests (no network/LLM; fake clients):

```bash
python3 code/tests/test_tools.py
python3 code/tests/test_agent.py
python3 code/tests/test_evaluator.py
```

## How it works

**Deterministic tools** (`code/tools/`, strict `as_of` everywhere; see
`SPEC.md` §7 for the verified formulas):

- `get_campaign_brief` — parses the 30 campaign briefs by their declared
  `campaign_id`.
- `get_eligible_scopes_and_limits` — eligible scopes (`eligible=1` only),
  scope caps, and the latest ad-limit row effective+reported by `as_of`.
- `get_performance_metrics` — per (ad, eligible scope): delivery spend,
  qualifying outcomes from the latest outcome snapshot ≤ `as_of`, secondary
  rate from the latest secondary snapshot ≤ `as_of` (window closed iff
  numerator present and settled; unclosed ⇒ `null`, never `0`; confirmed
  zero ⇒ numeric `0`), primary metric by objective (`cost_per_outcome`,
  `max_confirmed_outcomes`, `net_value` incl. signed-terms parsing).
- `get_ab_tests` — completed comparisons via arm deliveries in case scopes,
  filtered by `reported_on` and `delivery_date` ≤ `as_of`.
- `get_ad_creatives` — catalog copy/CTA/media resolution (incl. carousel
  multi-path ads) plus video segment metrics.
- `greedy_allocation_suggestion` — deterministic greedy fill of fundable pairs
  in objective-efficiency order to cumulative cap room, with per-scope/ad
  headroom and funded totals. Matches all 37 worked samples exactly; the
  planner must use it verbatim unless the question specifies another structure
  (named order, reservations, at-most-one, fixed amounts, projections).
- `validate_plan` — hard validator: exact schema, Decimal-exact budget
  reconciliation, eligibility, cumulative scope/ad caps, campaign/peer ad
  checks, evidence `source_id` existence (reports case-tied), confirmed-primary
  + confirmed-pass-guardrail funding rule, and plan-vs-computed metric checks.

**Creative inspection** (`code/tools/creative_inspector.py`) runs **only when
triggered**: a completed A/B comparison is present, a leading video shows >50%
segment playback drop-off, the question asks about creative/copy/image/video, or
fundable variants are near-tied with different creative (max 3 ads/case). It
inspects copy/CTA text, images, and video frames (ffmpeg: start, quartiles,
best-CTA segment) together with segment metrics, filtered to `as_of`. Results
are cached on disk by `(ad_id, sha256(media bytes + copy/CTA))` (validated by
model, prompt version, and filtered segment set) so repeated assets across the
500 cases are analyzed once.

**Agent** (`code/agent.py`, prompt `planner-v8`): fetch tools → conditional
inspection → one structured-output planner call over a compact evidence packet
(incl. headroom and funded totals so the LLM never does cap/arithmetic reasoning
in its head) → deterministic assembly of `decision_metrics_json` from tool
outputs and Decimal-exact `unallocated_budget_usd` → `validate_plan`; exact
validator errors are fed back for up to 2 self-correction retries. Full traces
(tool calls/args/outputs, trigger decision, LLM usage/latency, retries, final
plan) are written per case to `code/traces/`.

**A/B comparisons:** completed tests relevant to a case are reported from the
trace A/B tool output (both arms' primary/secondary vs the limit, exact recorded
`arm_id`s in `arms`, control/treatment labels copied from packet text or omitted
if ambiguous). Proposed tests state arms/varied/held_fixed plus a
`decision_rule` with primary/secondary thresholds; test pricing/deadline fields
(`estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline`
only when the request gives a result deadline) are included when the question
prices a test, and a proposed test varying a creative element must pair with a
matching creative recommendation (validator-enforced).

**Evaluator** (`code/evaluator.py`): audits every case in three dimensions —
evidence retrieval (required tools, `as_of` args, recomputation equality, zero
post-`as_of` leakage, trigger fidelity), reasoning/claim grounding
(deterministic cross-checks of every emitted number/ID against trace tool
outputs, plus the LLM judge rubric v3 for rationale/creative/comparison
quality), and decision compliance (independent `validate_plan`, pending-vs-zero,
greedy-deviation/unallocated justifiability). See `SPEC.md` §9 for the sample-run
findings and the judge-independence caveat (judge and planner may share a model
family; hard constraints are always decided deterministically).

## Nondeterminism & reproducibility notes

- LLM/VLM calls are inherently nondeterministic (sampling, provider-side
  routing, CLI agent harnesses). The same code + backend + prompt version
  (`planner-v8`, inspector `creative-inspector-v1`, judge `judge-rubric-v3`)
  will not reproduce `output.csv` byte-for-byte; what is pinned by construction
  is the constraint surface: tool-computed metrics, greedy-default allocations,
  validator gating with retries, and deterministic CSV assembly/formatting.
- CLI backends resolve models from operator config outside this repo (Codex
  config default model + `CODEX_REASONING_EFFORT`; Antigravity `agy` account
  model/quota; OpenCode provider models). Traces record the resolved backend
  and model label per call; the production run mixed `gemini-4-hydrogen-low`
  (272 cases, until its quota reset window) with Codex (228 cases) — see
  `evaluation/usage_report.md` per-model breakdown.
- Parallel `--workers` changes wall-clock and trace latencies only; output row
  order always follows input order.
- Caches (`code/.cache/creative_inspections/`, `code/.cache/judge/`) affect
  cost/latency and can reuse earlier inspection/judge outputs across runs;
  delete them for fully fresh (and slower/pricier) reproduction. Neither cache
  is included in `code.zip`.
- Provider quota exhaustion mid-run fails only the affected cases; checkpoint/
  resume (optionally on another backend) completes them without overwriting
  finished rows.

## Layout

```text
code/
  main.py            entrypoint (flags, checkpointing, CSV writing)
  agent.py           orchestrator + planner prompt/schema
  llm_client.py      http / opencode-cli / codex-cli / antigravity-cli backends
  evaluator.py       trace+CSV auditor -> evaluation reports
  tools/             deterministic tools (+ creative_inspector, allocator, validator)
  tests/             test_tools.py, test_agent.py, test_evaluator.py,
                     compare_runs.py (agent vs sample), verify_output.py (strict CSV check)
  traces/            per-case agent traces (scored run; packaged in code.zip)
  evaluation/        evaluation.md + usage_report.md (packaged in code.zip)
  SPEC.md            verified contract & phase addenda (read this first)
  requirements.txt   stdlib-only note
```

`code/evaluation/main.py` is an unused starter placeholder and is harmless.
