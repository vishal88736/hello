# Token Usage & Cost Report

- Generated: 2026-12-13T01:50:05.777369+00:00
- Run audited: 500 requests (`/home/vishal/D DRIVE/hackerrank/dataset/marketing_requests.csv`), traces from `/home/vishal/D DRIVE/hackerrank/code/traces`
- Agent backend(s) in traces: antigravity-cli, codex-cli
- Agent model(s) in traces: codex-cli-config-default, gemini-4-hydrogen-low
- Judge: backend=codex-cli model=codex-config-default mode=all

## Agent run (from traces)

| Call type | Calls | Input tokens | Output tokens | Latency (s) | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- |
| Planner (incl. retries) | 511 | 9895299 | 801787 | 8736.5 | 0.0000 |
| Creative inspection (LLM/VLM, non-cache) | 331 | 6570759 | 186524 | 4494.2 | 0.0000 |
| **Total agent** | **842** | **16466058** | **988311** | **13230.7** | **0.0000** |

- Average tokens per request: 34908.7 (input 32932.1 + output 1976.6)
- Estimated cost per request (USD): 0.0000 at input $0.0/1M, output $0.0/1M tokens
- Planner retries: 11 extra attempts over 511 planner calls (retry rate 2.2% of planner calls were retries)
- Creative inspection cache: 209 hits / 540 triggered ad inspections in final traces (38.7% hit rate in this run; earlier development runs populated the cache)

### Per-model breakdown (agent)

| Model | Calls | Input | Output |
| --- | --- | --- | --- |
| codex-config-default | 455 | 10383658 | 243419 |
| gemini-4-hydrogen-low | 387 | 6082400 | 744892 |

## Judge run (this evaluation)

- Judged cases: 500 (fresh calls 500, cache hits 0)
- Judge tokens: input 10998142 + output 67652 = 11065794 (fresh calls only)
- Judge latency: 4257.3s total (fresh calls)
- Judge estimated cost (USD): 0.0000 at the same assumed rates

| Judge model | Calls | Input | Output |
| --- | --- | --- | --- |
| codex-config-default | 500 | 10998142 | 67652 |

## Cost assumptions & notes

- Price assumptions: input $0.0 per 1M tokens, output $0.0 per 1M tokens (CLI flags `--price-input-per-million`/`--price-output-per-million`). With subscription-style CLI backends (no per-token billing), pass 0 and treat token counts as the cost driver.
- Token counts are as reported by the backend in traces (`usage` fields); calls without reported usage contribute 0 to token sums but are counted in call totals. No API keys or credentials are included in this report.
