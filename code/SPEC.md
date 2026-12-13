# SPEC — HackerRank Orchestrate December 2026: "Are the Campaigns Working?"

Phase 1 inspection spec. **No agent is built yet.** Everything below is taken from
files actually read/inspected — nothing is guessed. Where the published text does
not pin down a formula, this spec says so explicitly and lists it as a Phase 2
verification item instead of inventing a rule.

## 0. Provenance and sources read

- The session working directory (`/home/vishal/D DRIVE/hackerrank`) was **empty** at
  session start (verified with `ls -la` / `find`). The starter was restored,
  unchanged, from the official public repo
  `interviewstreet/hackerrank-orchestrate-december26` (same repo linked in
  `README.md`), excluding `.git`. Participant inputs under `dataset/` were not modified.
- Read completely: `AGENTS.md`, `problem_statement.md`, `SUBMISSION.md`,
  `agent_trace_instructions.md`, plus `README.md` and `dataset/output_json.md`.
- Inspection script run for Phase 1: `/tmp/opencode/inspect_phase1.py` (+ two small
  follow-up checks), output saved to `/tmp/opencode/inspect_phase1_out.txt`.
  It printed exact CSV headers/sample rows, every SQLite table + `PRAGMA table_info`
  + 2 sample rows, and `campaign_briefs/` / `media/` inventories summarized below.

### Starter files in `code/` (all empty, 0 lines)

| File | State |
| --- | --- |
| `code/main.py` | empty |
| `code/evaluation/main.py` | empty |
| `code/evaluation/evaluation.md` | empty |
| `code/evaluation/usage_report.md` | empty |

`dataset/output.csv` contains only the output header (see §2).

## 1. Input inventory

### 1.1 CSVs — exact headers and row counts

`dataset/sample_marketing_requests.csv` (37 rows) and `dataset/marketing_requests.csv`
(500 rows) have the **identical** header:

```text
case_id,campaign_id,question,as_of,decision_deadline,budget_usd,objective,success_event,outcome_value_usd,incentive_cost_usd,secondary_metric,secondary_operator,secondary_limit_pct
```

`dataset/sample_output.csv` (37 rows) header — this is also the required output header:

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Sample rows (first row of each file; long `question`/`rationale` text truncated here
only for display — full text is in the CSVs / inspection output):

- `sample_marketing_requests.csv` row 1: `case_01, campaign_03, as_of=2026-06-05,
  decision_deadline=2026-06-07, budget_usd=180.0, objective=cost_per_outcome,
  success_event=first_fulfilled_attributed_app_order, outcome_value_usd='',
  incentive_cost_usd='', secondary_metric=seven_day_uninstall_rate,
  secondary_operator='<=', secondary_limit_pct=10.0`. Question asks to divide $180
  using a completed Boston comparison and Seattle reports visible at cutoff, explain
  why the pending Seattle text result cannot change today's booking, and propose a
  single-thing test.
- `marketing_requests.csv` row 1: `case_36, campaign_02, as_of=2026-12-16,
  decision_deadline=2026-12-19, budget_usd=125, objective=net_value,
  success_event=net_fulfilled_featured_apple_unit, secondary_metric=
  late_gift_fulfillment_rate, secondary_operator='<=', secondary_limit_pct=6`.
- `sample_output.csv` row 1 (`case_01`): allocations `ad_12/scope_110/$55` and
  `ad_13/scope_29/$110`, `unallocated_budget_usd=15`, rationale begins
  "Use Boston text. The video is cheaper per order but misses the uninstall limit.
  In Seattle, the text ad's uninstall report arrives Jun 8, a day late for this
  decision. …"

Scored-request value distributions (verified by script, for planning only — not rules):
`objective` = `cost_per_outcome` 418, `net_value` 52, `max_confirmed_outcomes` 30;
`secondary_operator` = `<=` 490, `>=` 10 (so `meets_limit` logic must use the
per-request operator, never assume `<=`);
`outcome_value_usd` non-empty in 36/500, `incentive_cost_usd` non-empty in 10/500.

Join path stated in `problem_statement.md` ("Input"): use `case_id` to find case
scopes, `scope_id` to find their deliveries, `campaign_id` to find the shared brief.
Join delivery to the ad catalog on `ad_id`; catalog `ad_source` identifies campaign
vs peer ads; use each `delivery_id` to match an ad with its own performance reports.

### 1.2 SQLite databases — tables, schemas, counts, sample rows

All eight `.sqlite` files are read-only SQLite; each contains a single table. Column lists below
are exact `PRAGMA table_info` results (name:type, `PK` = primary key). Row counts are exact.

#### `ads.sqlite` — table `ads` (221 rows; 207 `campaign`, 14 `peer`; 30 distinct `campaign_id`)

```text
ad_id TEXT PK NOT NULL, campaign_id TEXT NOT NULL, ad_copy TEXT, cta TEXT,
media_path TEXT NOT NULL DEFAULT '', ad_source TEXT NOT NULL, brand TEXT NOT NULL
```

Row 1: `ad_28, campaign_06, "Bring four eligible phones and see whether your household
qualifies for the advertised AT&T unlimited plan…", cta='Shop Now',
media_path='media/att/bring-your-phone-still-1448495016928983.jpg',
ad_source='campaign', brand='AT&T'`.
Row 2: `ad_52, campaign_11, ad_copy='Discover the Calico Critters…', cta='Shop now',
media_path='media/barnes-and-noble/calico-critters-cozy-cottage-…mp4', ad_source='campaign', brand='Barnes & Noble'`.

#### `case_scopes.sqlite` — table `case_scopes` (1,239 rows)

```text
scope_id TEXT PK NOT NULL, case_id TEXT, country TEXT NOT NULL, region TEXT,
audience TEXT NOT NULL, platform TEXT NOT NULL, channel TEXT NOT NULL, device TEXT,
os TEXT, language TEXT, age_band TEXT, eligible INTEGER, max_spend_usd REAL
```

Row 1: `scope_01, case_10, KR, Seoul, 'working professionals considering a foldable
phone', Facebook, facebook_feed, mobile, iOS, ko-KR, 25–44, eligible=0, max_spend_usd=NULL`.
Row 2: `scope_02, case_06, US, 'United States', 'platform engineering leads', Facebook,
facebook_feed, mobile, iOS, en-US, 18+, eligible=1, max_spend_usd=74.0`.
Verified: `eligible` ∈ {1: 726 rows, 0: 468, NULL: 45}; `max_spend_usd` NULL in 593 rows.

#### `delivery_report.sqlite` — table `delivery_report` (2,155 rows)

```text
delivery_id TEXT PK NOT NULL, scope_id TEXT NOT NULL, delivery_date TEXT NOT NULL,
impressions INTEGER NOT NULL, clicks INTEGER NOT NULL, interactions INTEGER,
video_starts INTEGER, spend_usd REAL NOT NULL, ad_id TEXT NOT NULL
```

Row 1: `delivery_01, scope_110, 2026-05-26, impressions=6400, clicks=168,
interactions=245, video_starts=1040, spend_usd=72.0, ad_13`.
Row 2: `delivery_02, scope_110, 2026-05-26, impressions=6400, clicks=132,
interactions=164, video_starts=NULL, spend_usd=72.0, ad_12`.

#### `outcome_reports.sqlite` — table `outcome_reports` (4,571 rows)

```text
report_id TEXT PK NOT NULL, delivery_id TEXT NOT NULL, event TEXT NOT NULL,
stage TEXT NOT NULL, count INTEGER, reported_on TEXT NOT NULL, settles_on TEXT,
measurement_definition TEXT
```

Row 1: `outcome-report_01, delivery_01, event=attributed_new_install, stage=funnel,
count=25, reported_on=2026-05-29, settles_on=NULL, measurement_definition=NULL`.
Row 2: `outcome-report_02, delivery_01, event=first_fulfilled_attributed_app_order,
stage=outcome, count=12, reported_on=2026-05-29, settles_on=NULL`.

#### `secondary_reports.sqlite` — table `secondary_reports` (2,193 rows)

```text
report_id TEXT PK NOT NULL, delivery_id TEXT NOT NULL, metric TEXT NOT NULL,
numerator INTEGER, denominator INTEGER, window_days INTEGER NOT NULL,
reported_on TEXT NOT NULL, settles_on TEXT
```

Row 1: `secondary-report_01, delivery_01, seven_day_uninstall_rate, numerator=3,
denominator=25, window_days=7, reported_on=2026-06-03, settles_on=NULL`.
Row 2: `secondary-report_02, delivery_02, seven_day_uninstall_rate, numerator=1,
denominator=25, window_days=7, reported_on=2026-06-03, settles_on=NULL`.

#### `ad_limits.sqlite` — table `ad_limits` (792 rows)

```text
limit_id TEXT PK NOT NULL, scope_id TEXT NOT NULL, ad_id TEXT NOT NULL,
max_spend_usd REAL, remaining_capacity INTEGER, effective_on TEXT NOT NULL,
reported_on TEXT NOT NULL, reason TEXT NOT NULL
```

Row 1: `ad-limit_01, scope_110, ad_12, max_spend_usd=55.0, remaining_capacity=12,
effective_on=2026-06-05, reported_on=2026-06-05, reason='Boston operations cleared up
to $55 of additional spend for this placement and variant.'`
Row 2: `ad-limit_02, scope_114, ad_71, max_spend_usd=0.0, remaining_capacity=NULL,
effective_on=2026-05-10, reported_on=2026-05-10, reason="The creative names the
other market's parlour."`

#### `ab_tests.sqlite` — table `ab_tests` (210 rows)

```text
comparison_id TEXT PK NOT NULL, arm_id TEXT PK NOT NULL, delivery_id TEXT PK NOT NULL,
assignment_method TEXT NOT NULL, changed_element TEXT NOT NULL, held_fixed TEXT NOT NULL,
reported_on TEXT NOT NULL
```

Row 1: `ab-test_01, arm_01, delivery_01, assignment_method='Arm A drew its control
group at random from "new eligible iPhone customers". Starbucks ran this ad in Boston
on 2026-05-26.', changed_element='This is the Starbucks control in Boston. The caption
opens with "On a tight break? Order in the Starbucks app…". The button reads
"Install Now". Arm B contains the change. The attachment changed from video to text
only.', held_fixed='Both arms shared copy, CTA label, offer, audience, placement,
delivery dates, and total arm spend…', reported_on=2026-06-03`. Row 2 is the matching
`arm_02`/`delivery_02` treatment row for `ab-test_01`.

#### `video_segment_metrics.sqlite` — table `video_segment_metrics` (594 rows)

```text
segment_report_id TEXT PK NOT NULL, delivery_id TEXT NOT NULL,
segment_start_ms INTEGER NOT NULL, segment_end_ms INTEGER NOT NULL,
playbacks_at_start INTEGER NOT NULL, playbacks_at_end INTEGER NOT NULL,
cta_clicks INTEGER, reported_on TEXT NOT NULL
```

Row 1: `video-segment_01, delivery_03, 0–3000 ms, playbacks_at_start=1180,
playbacks_at_end=690, cta_clicks=14, reported_on=2026-05-28`.
Row 2: `video-segment_02, delivery_03, 3000–4000 ms, playbacks_at_start=690,
playbacks_at_end=580, cta_clicks=36, reported_on=2026-05-28`.

Date-ish columns present across stores (exact names, verified above): `as_of` and
`decision_deadline` (requests); `delivery_date` (delivery); `reported_on` and
`settles_on` (outcome, secondary); `reported_on` (ab_tests, video segments);
`effective_on` and `reported_on` (ad_limits). **Which of these gates inclusion for
each store is not spelled out field-by-field in `problem_statement.md`** — see §3.1/§6.

### 1.3 `dataset/campaign_briefs/`

30 files, all Markdown (`.md`), no subdirectories. Filenames are brand slugs
(`amazon.md`, `amul.md`, `apple.md`, `att.md`, …, `starbucks.md`, `target.md`).
Every brief has the same structure (verified across all 30): a `# Brand · Title`
heading, a `- **Campaign ID** \`campaign_NN\`` line, `## What the campaign is about`,
`## Success criteria` (primary metric + qualifying outcome), and `## Budget`
(total budget, testing allowance, decision deadline). Example (`amazon.md`,
`campaign_18`): goal "place and receive their first grocery order…", primary metric
"Cost per fulfilled first grocery order", qualifying outcome "One paid, fulfilled
first grocery order per eligible customer", total budget USD 640, testing allowance
up to USD 320, decision deadline within four days of the reporting cutoff.

### 1.4 `dataset/media/`

88 media files under 39 top-level brand directories (no files at the top level):
60 `.jpg` images (`image/jpeg`) and 28 `.mp4` videos (`video/mp4`). Examples:
`media/amazon/grocery-feeding-a-household-1075967455322605.mp4`,
`media/amul/nashik-scooping-parlour-1931441694681199.jpg`,
`media/att/bring-your-phone-video-1001434886017838.mp4`. Ads reference these via
`ads.media_path` (may be `''`).

## 2. Required output — exact schema and JSON keys

### 2.1 `output.csv`

Header (exact order, from both `dataset/output.csv` and the problem statement):

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

- Exactly **500** data rows for the scored run, one per `case_id` in
  `marketing_requests.csv`; the 37-row sample matches the 37 sample requests by `case_id`.
- Every `_json` cell is a JSON **array of objects**; use `[]` when there are no entries.
- File encoding: UTF-8, LF line endings, compact single-line JSON in populated JSON
  cells (`SUBMISSION.md`). Add forecast/uncertainty/test-feasibility fields only when
  the request calls for them.

### 2.2 Every JSON object key found in `dataset/sample_output.csv`

Key/type counts below were computed over all 37 sample rows (270 decision-metric
entries, 59 allocation entries, 7 creative entries, 9 comparison entries, 752
evidence refs). "Guide" = `dataset/output_json.md`; "Observed" = actually present in sample.

#### `allocations_json` — non-empty in 35/37 rows (empty: `case_13`, `case_34`, observed)

| Key | Type in sample | Notes |
| --- | --- | --- |
| `ad_variant_id` | string (59/59) | Guide: "the ad variant ID" |
| `scope.scope_id` | string (59/59) | nested object `scope` only ever shows `scope_id` in sample |
| `allocation_usd` | integer (59/59) | USD amount for that placement |

#### `decision_metrics_json` — non-empty in 37/37 rows (270 entries; one per ad+scope that affects the decision)

Top-level keys: `ad_variant_id` (str, 270), `scope.scope_id` (str, 270),
`primary` (dict, 270), `secondary` (dict, 270), plus optional keys
`spend_usd` (numeric int/float, 266/270) and `qualifying_outcomes` (int, 266/270).
The 4 entries lacking `spend_usd`/`qualifying_outcomes` are exactly the 4 entries
whose `secondary` carries `numerator`/`denominator` (observed correlation; meaning
to be confirmed in Phase 2, not assumed).

`primary` keys (all 270): `name` (str), `value` (int 10 / float 260), `unit` (str),
`status` (str). Observed `primary.name`: `cost_per_outcome` 244,
`net_value` 16, `max_confirmed_outcomes` 10. Observed `primary.status`: `confirmed` 270/270.

`secondary` keys (all 270 unless noted): `name` (str), `value` (float 206 / `null` 64),
`unit` (str), `status` (str), `operator` (str), `limit` (int 8 / float 262),
`meets_limit` (bool 206 / `null` 64), and optional `numerator` (int, 4),
`denominator` (int, 4). Observed `secondary.status`: `confirmed` 206, `pending` 64.
In the sample, `secondary.name` always equals the request's `secondary_metric`, and
every `pending` entry has `value=null` and `meets_limit=null` (64/64); every
`confirmed` entry has a numeric value and boolean `meets_limit`.

Guide-defined `status` vocabulary (`output_json.md`): `confirmed` = settled by the
cutoff; `pending` = still expected; `unavailable` = no usable value at cutoff (e.g.
report missing or denominator zero); `partial_window` = covers part of the
measurement window; `projected` = from a forecast. Only `confirmed`/`pending`
were observed in the sample; the other three must not be emitted without a
Phase-2-verified mapping. For the secondary metric the guide requires `operator`
and `limit`, with `meets_limit` = `true`/`false`, or `null` if evidence can
establish neither.

#### `creative_recommendations_json` — non-empty in 7/37 rows

Cases (observed): `case_01`, `case_30`, `case_32`, `case_33`, `case_34`, `case_636`, `case_637`.
Keys: `ad_variant_id` (str, 7/7), `element` (str, 7/7), `proposed_change` (str, 7/7),
`reference` (str, 5/7), `reason` (str, 4/7), `source_id` (str, 4/7). The guide also
allows `ad_variant_id: null` for a new idea with no base variant — **not observed**
(all 7 sample entries have a string ID); `reference` holds the timestamp / image
detail / line of copy when one matters, with the source cited in `evidence_refs_json`.

#### `comparisons_json` — non-empty in 7/37 rows (9 entries: 2 analyzed + 7 proposed)

Same 7 cases as creative recommendations (observed). Common keys: `status` (str),
`comparison_id` (string for analyzed, `null` for proposed), `arms` (list of strings),
`varied` (list of strings), `held_fixed` (list of strings).
Analyzed-only key: `finding` (str, 2/2). Proposed-only key: `decision_rule` (str, 7/7).
Optional feasibility keys, present on 2/2 of the priced proposals (`case_636`, `case_637`):
`estimated_cost_usd` (int), `available_for_test_usd` (int), `fits_budget` (bool).
`fits_deadline` is **not present anywhere in the sample**; the guide says to include
it only when the request gives a deadline for the test result. Guide rules: analyzed
entries use `status="analyzed"` with recorded comparison/arm IDs and report primary +
secondary results per arm (which arms met the secondary limit, which results pending;
include spend and qualifying outcomes for cost-per-outcome, or the counts behind a
rate, when needed to check); if an arm spans several deliveries, identify them and
report the combined result when pooling is supported. Proposed entries use
`status="proposed"`, `comparison_id=null`, short arm names, and put the switching
condition in `decision_rule`.

#### `evidence_refs_json` — non-empty in 37/37 rows (752 refs)

Keys (both str, 752/752): `source_id` (the record relied on), `detail` (the claim it
supports). Sample `source_id` forms include the `case_id` itself, `scope_NN`,
`outcome-report_NN`, `secondary-report_NN`, `ab-test_NN`, `video-segment_NN`,
`ad-limit_NN`, and brief/ad references.

## 3. Business rules — cutoff, windows, eligibility, caps, budgets

Stated rules are paraphrased from `problem_statement.md` (line refs to the file as
read) and `dataset/output_json.md` / `SUBMISSION.md` where noted. Observed sample
patterns are always labelled "Observed" and are **not** promoted to rules.

### 3.1 `as_of` cutoff

Stated: "Base today's allocation on the evidence available by `as_of`. The proposed
test is a plan for the client to consider later" (problem statement, "When to use an
A/B comparison"). The evaluator must check the agent "use[d] the evidence available
at the cutoff" (problem statement, "evaluation.md" section/setup; AGENTS.md:
"use `as_of` as the cutoff for historical evidence"). Scoring likewise considers
whether metrics/citations/rationale "follow from the evidence available by `as_of`"
(README "Evaluation").

Worked illustration (`case_01` sample rationale): the Seattle text ad's uninstall
report "arrives Jun 8, a day late for this decision" (`as_of=2026-06-05`), so it is
reported as `pending` with `value=null`/`meets_limit=null` and cannot change the booking.

**Not specified field-by-field in the published text:** for each store, which date
column gates inclusion (e.g. `reported_on`, `settles_on`, `delivery_date`,
`effective_on`) and how `settles_on`/`window_days` map to `confirmed` vs `pending`
vs `partial_window` vs `unavailable`. Phase 2 must derive and validate that mapping
against all 37 sample rows before any scored logic relies on it. Report IDs/dates
after `as_of` must never be used as allocation evidence (proposed tests excepted, as
future plans, not evidence).

### 3.2 Observation windows: `null` vs `0` (and status)

Stated (`output_json.md` + README + `SUBMISSION.md`):

- `[]` = no entries (empty JSON array).
- `null` = pending or undefined value / a value you can't report; pending counts use
  JSON `null`.
- `0` = a measured zero (confirmed zero counts use numeric `0` — never `null`).

Status vocabulary is defined in §2.2 (`confirmed`, `pending`, `unavailable`,
`partial_window`, `projected`). For secondary metrics, `meets_limit=null` when the
evidence can establish neither pass nor fail.

Windows: `secondary_reports.window_days` (with `numerator`/`denominator`) defines
the observation window for a secondary metric; a rate is only final once its window
has settled by the cutoff (exact mapping to verify, §6). Peer performance may be
used as a benchmark "only when the goal, audience, and measurement window are
comparable" (problem statement, "How to use creatives and peer ads"). When a request
depends on which portion of a video played, the window's bounds must be included
(same section).

Observed in sample: pending secondary ⇒ `value=null`, `meets_limit=null`,
`status="pending"` (64/64); one confirmed-zero secondary (`case_24`, value `0.0`,
`meets_limit=true`) proving `0` is used for measured zeros; primary `value` was
never `null` in the sample (all 270 `confirmed`) — this must **not** be generalised
into "primary is always confirmed" for the 500 scored rows.

### 3.3 Eligibility

Stated: `case_scopes` client scopes "carry eligibility and spend limits"
(problem statement, Files Provided); the decision must respect "eligibility, budget,
and the secondary metric limit" (evaluator section) and "check the eligible markets,
audiences, and channels" (AGENTS.md). Delivery dimensions (country, region, language,
age band, platform, placement, date, device/OS) decide **where** to invest.
The catalog's `ad_source` (`campaign` vs `peer`) identifies campaign and peer ads;
join delivery→catalog on `ad_id`.

Observed in sample (verified by script): every allocated `scope_id` has
`case_scopes.eligible = 1` (0 violations in 59 allocations); all 59 allocations and
all 270 decision-metric entries use `ad_source='campaign'` ads (peer ads appear only
as potential benchmarks/ideas — see §4). `eligible` can be `NULL` (45 scope rows) or
`0` (468); only `= 1` was ever allocated in the sample. Whether `NULL` means
"ineligible" beyond that observation, and exact peer-funding rules, are Phase 2
verification items — do not assume.

### 3.4 Ad and scope caps

Stated: `case_scopes` carries scope spend limits (`max_spend_usd`, nullable);
`ad_limits.sqlite` carries "Ad-specific spend or fulfillment limits" per
(`scope_id`, `ad_id`) with `max_spend_usd`, `remaining_capacity`, `effective_on`,
`reported_on`, and a human-readable `reason`. Briefs also state total budget /
testing allowance / decision deadline per campaign (context, not the per-request
budget — see §3.5).

Observed in sample (verified by script): grouping sample allocations by `scope_id`,
totals never exceed `case_scopes.max_spend_usd` where a cap exists (57 capped
groups, 0 violations). Applying `ad_limits` rows with `effective_on <= as_of` and
`reported_on <= as_of` also gave 0 violations, but only 6 (scope, ad) groups matched,
so that filter/precedence is **weakly evidenced** — Phase 2 must pin down: which row
wins when several match, whether `max_spend_usd` caps per-allocation or cumulative
spend, what `remaining_capacity` counts (unit unstated in schema; integer), and what
`NULL max_spend_usd` means (no limit vs zero). `max_spend_usd = 0.0` exists in the
data (e.g. `ad-limit_02`) and must be treated as a real cap until verified otherwise.

### 3.5 Budget reconciliation

Stated: each request has `budget_usd`; `unallocated_budget_usd` is "The budget left
after the recommended allocations"; "Leave unsupported spending unallocated"
(problem statement, intro). For proposed tests: "add the cost of both arms and any
one-time fees. Compare that estimate to the budget left after the rollout you
recommend… `unallocated_budget_usd` is calculated from the rollout allocations alone"
(problem statement, "When to use an A/B comparison") — i.e. a proposed test's
`estimated_cost_usd` is **not** deducted from `unallocated_budget_usd`.

Observed in sample (verified exactly, all 37 rows): `sum(allocation_usd) +
unallocated_budget_usd == budget_usd` from the matching sample request, with integer
`allocation_usd` values throughout; two sample rows allocate nothing
(`allocations_json=[]`, full budget unallocated). Never repair a CSV by editing it —
fix the generator and rerun (`SUBMISSION.md`, AGENTS.md).

Qualifying-outcome definition per request comes from `success_event` (and the brief's
success criteria); `objective` is one of `cost_per_outcome`, `net_value`,
`max_confirmed_outcomes` (scored distribution in §1.1). Exact formulas for
`net_value` (use of `outcome_value_usd`/`incentive_cost_usd`/signed contribution terms
in the question text) and for pooling deliveries are **not** stated in the problem
statement and are Phase 2 verification items (§6).

## 4. When creative inspection and A/B comparisons / test proposals are required

All paraphrased from `problem_statement.md` ("What you can compare", "When to use an
A/B comparison", "Match the creative to the placement", "How to use creatives and
peer ads") and `dataset/output_json.md`:

- **Inspect the creative when it could change the decision.** "Inspect the text,
  image, or video when a creative detail could affect what you fund or test."
  Use delivery dimensions to decide where to invest; use creative tags to decide
  what to keep or test next. A CTA such as "Order now" is part of the creative;
  how many people clicked it is a metric — judge both against the primary metric
  and secondary limit. If a detail changes the decision, cite the exact timestamp,
  image detail, or line of copy (`reference` + `evidence_refs_json` source).
- **Completed A/B comparison, when the dataset includes a relevant one:** use both
  arms to explain what changed, how the primary and secondary metrics moved, and
  whether the result changes the recommendation. Hold audience, placement, and offer
  fixed to isolate a creative change; when variants differ in several ways, compare
  the full ads and give a specific element credit only when the comparison isolates
  it. For language comparisons, check both the ad-copy language and the audience's
  language setting.
- **Proposed future A/B test, when more evidence would change the decision:** state
  what you'd compare, what you'd hold fixed, and which result on the primary and
  secondary metrics would change the plan (`decision_rule`). Base today's allocation
  on `as_of` evidence; the test is a later plan. If the request gives test prices,
  include `estimated_cost_usd` (both arms + fees), `available_for_test_usd` (budget
  left after rollout), and `fits_budget`; include `fits_deadline` only when the
  request gives a date for using the result, accounting for delivery + reporting
  time (see §2.2 — never observed in sample, so its exact inputs need Phase 2 checks).
- **Video segments:** inspect the relevant segment when e.g. the product demo appears
  late and consider testing a cut that opens with it; cite the timestamp, and include
  the window's bounds when the request depends on which portion played. Segment
  timestamps are measured from the start of the linked original video; segment
  engagement (`video_segment_metrics`) helps choose what to test, while qualifying
  outcomes decide whether to fund the change.
- **New creative requests:** give a usable brief — describe the image/video scene,
  headline/copy, and CTA as applicable — citing the creative details and campaign
  results behind the idea (`ad_variant_id=null` per guide when there is no base variant).
- **Peer ads:** a peer's creative can suggest something to test, but use supplied peer
  performance as a benchmark only when goal, audience, and measurement window are comparable.
- **Output obligation:** "Include a creative recommendation or A/B comparison where
  the request calls for one" (README). Observed sample: both JSON fields are `[]` in
  30/37 rows and populated in the same 7 rows — i.e. they are conditional, triggered
  by the request, **not** emitted for every case. The trigger must be derived from
  each request's evidence/question by the agent in later phases; hardcoding which
  `case_id`s get creative/comparison entries is prohibited.

## 5. Constraints carried into later phases (from the task brief + submission rules)

- Zero hardcoding of `case_id`s, test labels, or file-specific answers.
- Not a purely deterministic/regex-only pipeline: deterministic Python/SQL tools do
  exact filtering, math, and cap checks; an LLM/VLM agent orchestrates tools,
  inspects creatives (copy/image/video), interprets A/B evidence, and synthesises
  recommendations.
- `output.csv` at repo root must be machine-generated by running the solution;
  never hand-edit/patch rows. `dataset/` inputs stay intact.
- Final submission also needs (later phases, `SUBMISSION.md`): one evaluator verdict
  per scored `case_id` in `code/evaluation/evaluation.md`, scored agent traces in
  `code.zip`, and `code/evaluation/usage_report.md` (models, calls, tokens, cost for
  the full run that produced `output.csv`); keep secrets out of all artifacts.
- Logging: append-only `log.txt` beside `AGENTS.md` in the AGENTS.md format, every turn.

## 6. Open questions that MUST be verified in Phase 2 (do not guess)

1. **Cutoff mapping per store:** which date field(s) gate inclusion by `as_of`
   (`reported_on` vs `settles_on` vs `effective_on` vs `delivery_date`), and how
   they produce `confirmed` / `pending` / `partial_window` / `unavailable` /
   `projected`. Validate against all 37 sample rows.
2. **Outcome selection & pooling:** how `success_event`/`stage`/`event` in
   `outcome_reports` map to each objective; when multiple deliveries may be pooled
   (incl. multi-delivery A/B arms) and how spend/counts aggregate; role of
   `measurement_definition` text.
3. **`net_value` formula:** use of `outcome_value_usd`, `incentive_cost_usd`, and
   signed contribution terms stated in question text; `max_confirmed_outcomes` objective handling.
4. **Secondary rate math:** numerator/denominator sources, `window_days` matching
   (e.g. seven-day metrics), rate formula, denominator-zero handling, `>=` operators.
5. **Caps precedence:** multiple `ad_limits` rows per (scope, ad); per-allocation vs
   cumulative application of scope and ad caps; meaning of `NULL max_spend_usd` and
   of `remaining_capacity` (unit); whether brief testing allowance constrains proposals.
6. **Eligibility edges:** `eligible IS NULL` treatment; whether/how peer ads may ever
   be funded vs benchmark-only; language-match rule application (copy vs audience language).
7. **`decision_metrics_json` inclusion rule:** which ad+scope pairs get entries
   (sample: 270 entries / 37 cases, incl. non-allocated and failing options) and when
   `spend_usd`/`qualifying_outcomes`/`numerator`/`denominator` are emitted.
8. **Test feasibility fields:** exact inputs for `estimated_cost_usd`, `available_for_test_usd`,
   `fits_budget`, `fits_deadline`, sample sizes/timing when a request prices a test or
   gives a result deadline (no sample example of `fits_deadline` exists).
9. **Creative triggers & element taxonomy:** what in a request requires
   `creative_recommendations_json` / `comparisons_json` vs `[]`, derived per-case by
   the agent (never by case list).

## 7. Phase 2 addendum — tool layer (`code/tools/`) and verified formulas

Implemented in `code/tools/` (`briefs.py`, `scopes.py`, `performance.py`,
`ab_tests.py`, `creatives.py`, `validation.py`, shared `_db.py`), with
`code/tests/test_tools.py` (28 tests, all passing against the 37 samples).
The §6 questions are resolved as follows where evidence discriminates;
anything still undecidable is said so explicitly.

- **Entry set (resolves §6.7):** `decision_metrics` entries are exactly the
  (ad, scope) pairs delivered in scopes with `eligible = 1` for the case
  (`delivery_date <= as_of`). Sample DM scope set == eligible scope set in
  37/37 cases; products include failing/pending options, not only funded ones.
- **Spend / qualifying (resolves §6.2 for samples):** spend = sum of
  `delivery_report.spend_usd` over the pair's deliveries ≤ as_of. Qualifying =
  per delivery the **latest** `outcome_reports` snapshot with
  `event = success_event`, `stage = 'outcome'` (all success-event rows for
  provided requests are outcome stage — verified sample 526/526, scored
  1711/1711), `reported_on <= as_of`. Samples contain no duplicate success
  snapshots per delivery, so they cannot discriminate sum-vs-latest; the
  scored data shows snapshot semantics (62 pending-placeholder→settled pairs,
  105 numeric→numeric corrections), hence latest-wins (summing would
  double-count one cohort). A NULL-count latest row = pending outcome.
- **Secondary (resolves §6.4):** per delivery the latest snapshot with
  `metric = secondary_metric`, `reported_on <= as_of`; window closed iff
  numerator present and (`settles_on` NULL or ≤ as_of). Value =
  `round(100 * Σnum / Σden, 2)` over confirmed deliveries, Python
  round-half-even (9 exact .005 tie cases in sample primary values match
  half-even, not half-up). `meets_limit` judges the rounded reported value
  (raw-vs-rounded indistinguishable in samples — no discriminator exists).
  Unclosed/no snapshot ⇒ value `None`, `meets_limit=None`, status
  `pending`/`unavailable`; mixed confirmed+unclosed ⇒ `partial_window`
  with subset value and `meets_limit=None` (never observed in samples or
  scored run — semantics documented in `performance.py`, flagged for Phase 3).
- **Primary (resolves §6.3):** `cost_per_outcome = round(spend/qualifying, 2)`
  (qualifying 0 ⇒ `unavailable`/null); `max_confirmed_outcomes = qualifying`
  (unit `count`); `net_value = qualifying*unit_value − qualifying*incentive − spend`,
  unit_value from request `outcome_value_usd`, else per-ad signed terms
  explicitly published in the question (effective ≤ as_of; 6 scored cases,
  parser in `performance.py`). 10 scored `net_value` reservation cases state
  no per-unit value in request/question — historical primary is
  `unavailable` there and the tool returns components (spend/counts/incentive)
  for the Phase 3 agent to use with reservation economics. `incentive_cost_usd`
  never co-occurs with `outcome_value_usd` in any provided request.
- **Caps (resolves §6.5):** applicable ad-limit row = latest with
  `effective_on <= as_of` AND `reported_on <= as_of` (rows form decreasing
  temporal sequences; 6 sample binding rows cap ground-truth allocations
  exactly). `max_spend_usd` is never NULL in supplied data; 0 is a real cap.
  `remaining_capacity` is non-NULL in only 18 rows (17× `0` paired with
  `max_spend_usd=0`, plus sample `ad-limit_01` = 12); validator hard-blocks
  0 and bounds projected outcomes (allocation × historical outcomes/spend)
  for >0 — only `ad-limit_01` exercises the >0 path in provided data.
- **Eligibility (resolves §6.6 in part):** only `eligible = 1` scopes are
  fundable/have DM entries (sample); NULL/0 treated as not eligible. All
  sample DM/allocations use campaign ads of the request's campaign; validator
  rejects peer-source or wrong-campaign allocations (peer = benchmark only).
  Language-match application remains a Phase 3 agent judgement (§6.6 rest).
- **Guardrail funding rule (validator):** all 59 sample allocations have
  secondary `confirmed` + `meets_limit=true` and primary `confirmed`.
  `validate_plan` therefore errors on funding a confirmed-failing guardrail
  (always) and on funding an unclosed/pending/partial guardrail or
  unconfirmed primary by default (`allow_pending_guardrail=True` is an
  explicit caller override for pending only, with a warning). This is a
  conservative, sample-verified policy — whether any scored question
  explicitly instructs funding through a pending guardrail is a Phase 3 check.
- **A/B association (resolves §6.8 in part):** comparisons belong to a case
  via arm deliveries in the case's scopes; strict filter
  `ab_tests.reported_on <= as_of` AND `delivery_date <= as_of`. Matches both
  sample analyzed tests (`case_01`, `case_32`) and no others. `fits_deadline`
  inputs still have no worked example (§6.8 rest remains open for Phase 3).
- **`spend_usd`/`qualifying_outcomes`/`numerator`/`denominator` (§6.7 rest):**
  sample includes spend/counts in 266/270 entries (omitted only in `case_01`'s
  4) and numerator/denominator only in `case_636`/`case_637` (4 entries).
  Tool returns them always (rich records); the Phase 3 writer chooses the
  emitted subset — validator cross-checks any subset the plan does emit.
- **Creatives:** 6 ads have newline-separated multi-path carousels in
  `media_path`; tool splits/resolves each (all files exist once split).
  Creative trigger taxonomy (§6.9) remains Phase 3 agent work.
- **Scored smoke (all 500 cases through every tool, no crashes):** 1,107
  metric entries; primary pending/unavailable occur (e.g. cost_per_outcome
  pending 28, unavailable 10; net_value unavailable 20 = reservation cases);
  secondary pending 12 entries; 96 cases with a completed A/B comparison.
  No `partial_window` entries arise under the aggregation above.

## 8. Phase 3 addendum — multimodal agent (`code/agent.py`, `code/main.py`)

- **LLM client (`code/llm_client.py`, stdlib only):** backends `http`
  (OpenAI-compatible; `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`, also serves
  local Ollama), `opencode-cli` (`opencode run --format json`, `--file`
  attachments), and `codex-cli` (`codex exec --json`, native `-i` image
  attachments, prompt via stdin, optional `CODEX_REASONING_EFFORT`).
  `LLM_BACKEND=auto` order: http (keys/base set) → opencode-cli → codex-cli →
  local Ollama. `VLM_MODEL` selects a separate vision model from `LLM_MODEL`.
  Usage (input/output tokens) and latency are captured per call.
  **Environment finding:** all OpenCode free models (`muse-ember-1.1-free`
  included) exhausted their free quota mid-verification (HTTP 429,
  retry-after ≈2.4h); local Ollama `gemma4:e4b` worked but took ~5 min/case
  with poorer allocations, and the Claude CLI returned 403 (billing/org).
  The final 37-case verification run therefore used `codex-cli` with low
  reasoning effort (uniform backend/prompt `planner-v3` in all 37 traces).
  For the 500-case scored run, backend choice is a Phase 4 cost decision:
  codex-cli carries ~19k input tokens of agent-system overhead per call
  (~0.92M input tokens for the 37 sample cases) vs a direct HTTP API.
- **Creative inspector (`code/tools/creative_inspector.py`):** copy/CTA text
  analysis always; images attached as files; videos via ffmpeg frames
  (start/quartiles/best-CTA segment, scaled 640px) + `video_segment_metrics`
  summaries. Disk cache at `code/.cache/creative_inspections/` keyed by
  `(ad_id, sha256(media bytes + copy/CTA))` and validated against
  model+prompt-version — 30 ads cached during verification; in the final
  run, 18/37 cases triggered inspection with 32 cache hits. The orchestrator
  triggers inspection only on: completed A/B present, >50% video-segment
  playback drop-off on a leading variant, creative wording in the question,
  or near-tied fundable variants with different creative (max 3 ads/case).
- **Orchestrator (`code/agent.py`):** deterministic tool fetch (brief,
  scopes/caps, metrics, A/B, creatives, greedy suggestion) → conditional
  inspection → one structured planner call → deterministic assembly
  (`decision_metrics_json` copied from tool metrics, `unallocated`
  recomputed Decimal-exact) → `validate_plan` with exact errors fed back
  for up to 2 retries. Traces (`code/traces/<case_id>.json`) record tool
  calls+args+outputs, trigger decision, LLM calls with usage/latency,
  validation attempts, planner output, final plan, token totals.
- **Greedy allocator (`code/tools/allocator.py`, §7 follow-up):** discovered
  by analysing allocation mismatches — deterministic greedy fill
  (fundable pairs ranked by objective efficiency; fill to cumulative
  scope/ad cap room) matches sample allocations **and** unallocated
  exactly, 37/37. The planner must use the suggestion verbatim unless the
  question explicitly specifies a different structure (named order,
  reservations, at-most-one, fixed amounts, projections), deviation to be
  justified in the rationale. This moved allocation alignment from 30/37
  to 37/37. Question-specified structures in scored cases (§6.3/§6.8 leftovers)
  remain planner responsibilities on top of the suggestion.
- **Validator addition:** `CREATIVE_MISSING_FOR_PROPOSED_TEST` — a proposed
  comparison varying a creative element (copy/sentence/message/wording/
  headline/opening/image/video/…) with an empty `creative_recommendations_json`
  is an error (in samples, comparisons and creative recs are populated in
  exactly the same 7 cases). This fixed the last sample gap (`case_637`)
  via the retry loop.
- **Entrypoint (`code/main.py`):** `--input/--output/--limit/--workers`,
  `--resume` default-on checkpointing (atomic rewrite after every case,
  rows in input order, UTF-8/LF/compact JSON via `plan_to_row`), per-case
  traces, `--traces-dir/--cache-dir/--max-retries/--backend/--model/--vlm-model`.
  Defaults: `dataset/marketing_requests.csv` → repo-root `output.csv`.
  Verified live on samples (workers/resume/no-resume paths exercised);
  the 500-case default run is Phase 4.
- **Sample verification results (final, planner-v3 + codex-cli):**
  5-case diverse subset first (`case_01/02/12/13/636`: allocations exact
  5/5 after prompt fixes for A/B-entry checklist, ineligible-delivery packet
  evidence, exact-copy quoting, and phone-shot-to-opening guidance), then
  all 37: **validator pass 37/37, budget exact 37/37, allocations exact
  37/37, creative pattern 37/37, A/B pattern 37/37, decision_metrics core
  match 37/37** (`code/tests/compare_runs.py`). Iteration history:
  planner-v1 (muse) 5/5 allocations but `case_01` needed 2 retries;
  v2 (codex, greedy instruction in prose) 36/37 valid, allocations 30/37;
  v3 (deterministic greedy tool) 37/37 allocations. Sample traces currently
  occupy `code/traces/` (37 files, `planner-v3`/`codex-cli`); the scored
  run will add its own — packaging must select scored-case traces.
  Offline tests: `code/tests/test_tools.py` 29 tests, `code/tests/test_agent.py`
  5 tests (fake-LLM retry/cache/formatting + greedy-vs-sample), all passing.

## 9. Phase 4 addendum — evaluator (`code/evaluator.py`)

- **Auditor structure:** per case, three dimensions with named checks in
  `code/evaluation/evaluation.md`: (1) *Evidence* — required tool calls
  present with `as_of` == request cutoff, trace outputs equal independent
  recomputation (brief/scopes/metrics/A-B), zero post-`as_of` leakage in
  planner-facing evidence, applicable ad-limits by cutoff, creative-inspection
  trigger fidelity vs `agent.needs_creative_inspection`; (2) *Reasoning* —
  plan == trace final_plan, decision_metrics grounded in trace metrics,
  evidence source_ids exist (reports case-tied; delivery/scope/segment/
  comparison/limit/ad IDs existence-checked globally — ground truth cites
  cross-case deliveries as creative evidence), comparison IDs/arms match,
  creative ads exist in trace creatives, rationale money/percent grounding
  (identifiers/dates stripped; question-stated, derived-difference, quotient,
  and complement values allowed), plus LLM-as-judge (rubric v3, scores
  rationale/creative/comparisons/evidence 1–5; packet includes caps,
  applicable ad caps, greedy suggestion, per-pair allocation_cap_audit, and
  validator result so the judge need not re-derive deterministic facts;
  results disk-cached by plan hash under `code/.cache/judge/`);
  (3) *Decision* — independent `validate_plan`, pending-vs-zero consistency,
  greedy-deviation/unallocated justifiability (heuristic warns).
- **Final sample-run results (37 cases, planner-v4/v5 traces, judge v3):**
  Evidence **37/37 pass**, Decision **37/37 pass**, Reasoning **24 pass /
  10 warn / 3 fail** (judge means: rationale 4.35, creative 4.71,
  comparisons 3.86, evidence 4.51). compare_runs vs ground truth remains
  perfect on the regenerated agent output (validator/budget/allocations/
  creative/A-B/metrics all 37/37). Remaining judge fails are rationale-quality:
  `case_17` (travel/hard-stop explanation muddled; judge also initially
  reversed ad caps — cap-audit packet fixed that part), `case_19` (judge
  still claims the 2026-07-10 deadline is invented although it is
  `request.decision_deadline` — judge hallucination; revisit-if-clears
  completeness), `case_31` (expansion-room scope reversed in rationale —
  genuine). Warns are mostly score-3 completeness items. These are recorded
  honestly in the report; allocations/evidence/decisions are unaffected.
- **Systemic bugs found by the evaluator and fixed before the 500-case run:**
  (i) planner hallucinated evidence IDs (`outcome-report_06` for `case_02`) →
  `validate_plan` now existence-checks every `source_id` (reports case-tied),
  feeding errors into the agent retry loop (regression test added);
  (ii) inspector included video segments reported after `as_of` →
  `inspect_creative(..., as_of=)` filters segments and cache-validates the
  filtered segment set (regression test added; `case_01` re-run clean);
  (iii) analyzed-comparison `arms` embellished (`arm_01/ad_13 video`) →
  planner must emit exact recorded arm_ids (prompt v5; `case_01/32` re-run clean);
  (iv) rationales omitted question-requested intermediate calculations
  (combined totals, per-arm affordability, sensitivity scenarios, leaders,
  travel decisions, engagement-metric comparisons, cap-room expansion claims)
  → prompt v4 rule 8 + rule 6 additions; (v) evaluator-side false positives
  fixed: rationale-number heuristic (identifier/date stripping, question and
  derived values), judge packet missing caps/greedy/validator data (now
  included + cap audit + deadline calibration), model-label grouping in
  usage report. Judge remains the same model family as planner (codex-cli
  config default) — independence caveat is printed in the report header.
- **Usage report (`code/evaluation/usage_report.md`):** generated from the
  audited traces (planner/inspector calls, tokens, latency, retries, cache
  hits) plus the judge's own fresh-call usage; prices are flag-configurable
  (default $0 for subscription CLI backends — token counts are the driver).
  Final sample agent totals: 68 calls, 1,555,272 input + 37,959 output
  tokens (codex-cli overhead dominates; see §8 Phase 4 backend decision).
  Judge results are cached, so re-evaluating unchanged plans costs $0 fresh
  tokens and reports cache hits separately.
- **Tests:** `code/tests/test_evaluator.py` (4 tests: fake-judge clean case,
  leakage detection, missing trace, report rendering) plus tool/agent suites
  (30 + 6 tests) all passing. Phase 5 (scored run) must re-run the evaluator
  on the 500-case traces/CSV with `--requests dataset/marketing_requests.csv
  --output output.csv` (judge mode `all` is expensive at 500 cases — consider
  `--judge-mode failures` or a budget-capped sample, and decide the backend
  cost question in §8 first).

## 10. Phase 5 addendum — production run, verification, packaging

- **Pre-flight (this phase):** deterministic headroom (`remaining_*_cap_usd`
  after greedy) and `funded_totals` added to the allocator tool + planner packet
  (prompt v6/v7; v8 travel/hard-stop semantics); `case_31` re-verified PASS
  clean; `case_17` deterministic dims pass with rationale matching sample
  semantics (judge still fails it on its own contrary interpretation —
  documented judge limitation). Sample traces isolated to `sample_traces/`
  (repo root, outside `code/`); `code/traces/` holds scored traces only.
  Evaluator per-case verdict coverage confirmed (one row per request; final
  report has 500 rows). Backend confirmed by the user as Antigravity
  `hydrogen 4` → implemented `antigravity-cli` backend (default model
  `gemini-4-hydrogen-low`, the signed-in account's model list), live-probed
  (text 10s, vision correct), after the user completed interactive `agy`
  sign-in (a pasted OAuth code from a timed-out PKCE attempt was not used/logged).
- **Production run:** 10-case checkpointed smoke (10/10 valid, 91s at
  4 workers, cache 32→44 ads), then the full run resumed to 500 rows:
  272 cases on Antigravity `gemini-4-hydrogen-low` until its individual quota
  reset window (~3h20m, hit near input-order case_379; checkpoint preserved
  progress), remaining 228 on Codex-CLI (low reasoning), all prompt
  `planner-v8`. Final `output.csv`: **strict verifier PASS** — exact header,
  500/500 case coverage, UTF-8/LF, single-line compact canonical JSON,
  no NaN/Infinity, **500/500 `validate_plan`**. `output.csv` was generated
  only by `code/main.py` (never hand-edited; resume deletions were only of
  rows/cases in temporary verification outputs).
- **Final evaluator (500 cases):** Evidence **500/500 pass**, Decision
  **485 pass / 15 warn / 0 fail** (warns are greedy-deviation heuristics on
  question-structured cases; the hard validator itself is 500/500), Reasoning
  **200 pass / 217 warn / 83 fail** (judge-driven; means rationale 4.12,
  creative 4.09, comparisons 3.81, evidence 4.26); overall 194/223/83 with
  500 per-case verdict rows in `code/evaluation/evaluation.md`. Usage:
  agent 842 calls, 16,466,058 input + 988,311 output tokens (per-model split
  in the report), planner retries 11/511 (2.2%), creative cache 209 hits /
  540 triggered inspections in final traces; judge 500 fresh calls
  (10,998,142 input + 67,652 output). Prices remain flag-configurable ($0
  default for subscription CLI backends).
- **Packaging:** `code/README.md` + comment-only `requirements.txt` added;
  `code.zip` staged cleanly from `code/` excluding `.cache/`, `__pycache__`,
  dataset, secrets, and nested zips (sample traces live outside `code/`),
  then extracted and layout-verified (reports at zip root under
  `evaluation/`, 500 scored traces, no sample traces). `chat_transcript.zip`
  commands are provided for post-session execution (per-session OpenCode
  export after this session closes; see log/README handoff in the Phase 5
  log entry).
