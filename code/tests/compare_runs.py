"""Compare an agent output.csv against ground-truth sample_output.csv.

Prints per-case failures and a pass/fail summary across: schema/validator
validity, budget reconciliation, guardrail compliance (inside validator),
allocation alignment (exact (ad, scope, amount) sets + overlap), and
creative/A-B coverage (non-empty pattern and analyzed comparison ids).
Exit code 1 when any case fails validation or budget reconciliation.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_DIR.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from tools import validate_plan  # noqa: E402


def _load(path: Path) -> dict[str, dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {row["case_id"]: row for row in csv.DictReader(fh)}


def _plan(row: dict) -> dict:
    plan = {}
    for key, raw in row.items():
        plan[key] = json.loads(raw) if key.endswith("_json") else raw
    plan["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
    return plan


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Compare agent output vs sample ground truth")
    parser.add_argument("--agent", required=True)
    parser.add_argument("--sample", default=str(REPO_ROOT / "dataset" / "sample_output.csv"))
    args = parser.parse_args(argv)

    agent = _load(Path(args.agent))
    sample = _load(Path(args.sample))
    common = sorted(set(agent) & set(sample))
    summary = {
        "cases_compared": len(common),
        "missing_in_agent": sorted(set(sample) - set(agent)),
        "extra_in_agent": sorted(set(agent) - set(sample)),
        "validator_pass": 0,
        "budget_exact": 0,
        "allocations_exact": 0,
        "allocations_any_overlap": 0,
        "creative_pattern_match": 0,
        "ab_pattern_match": 0,
        "metrics_match": 0,
    }
    failures: list[str] = []

    for case_id in common:
        a_row, s_row = agent[case_id], sample[case_id]
        a_plan, s_plan = _plan(a_row), _plan(s_row)
        notes: list[str] = []

        validation = validate_plan(case_id, a_plan)
        if validation["valid"]:
            summary["validator_pass"] += 1
            summary["budget_exact"] += 1  # validator enforces exact reconciliation
        else:
            notes.append(f"validator: {validation['errors'][:3]}")

        def alloc_set(plan):
            return {
                (a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                for a in plan["allocations_json"]
            }

        a_alloc, s_alloc = alloc_set(a_plan), alloc_set(s_plan)
        if a_alloc == s_alloc:
            summary["allocations_exact"] += 1
            summary["allocations_any_overlap"] += 1
        else:
            notes.append(f"allocations agent={sorted(a_alloc)} sample={sorted(s_alloc)}")
            if {(x, y) for x, y, _ in a_alloc} & {(x, y) for x, y, _ in s_alloc}:
                summary["allocations_any_overlap"] += 1

        a_creative = bool(a_plan["creative_recommendations_json"])
        s_creative = bool(s_plan["creative_recommendations_json"])
        if a_creative == s_creative:
            summary["creative_pattern_match"] += 1
        else:
            notes.append(f"creative non-empty agent={a_creative} sample={s_creative}")

        def analyzed_ids(plan):
            return {c["comparison_id"] for c in plan["comparisons_json"] if c.get("status") == "analyzed"}

        if analyzed_ids(a_plan) == analyzed_ids(s_plan):
            summary["ab_pattern_match"] += 1
        else:
            notes.append(f"analyzed ids agent={analyzed_ids(a_plan)} sample={analyzed_ids(s_plan)}")

        def metric_core(plan):
            out = {}
            for m in plan["decision_metrics_json"]:
                out[(m["ad_variant_id"], m["scope"]["scope_id"])] = (
                    m["primary"]["value"], m["primary"]["status"],
                    m["secondary"]["value"], m["secondary"]["status"], m["secondary"]["meets_limit"],
                )
            return out

        if metric_core(a_plan) == metric_core(s_plan):
            summary["metrics_match"] += 1
        else:
            notes.append("decision_metrics core mismatch vs sample")

        if notes:
            failures.append(f"{case_id}: " + " | ".join(notes))

    print("=== comparison summary ===")
    for key, value in summary.items():
        print(f"{key}: {value}")
    print("\n=== per-case failures (allocation/pattern/metric notes) ===")
    if failures:
        for line in failures:
            print(line)
    else:
        print("(none)")
    print(
        f"\nRESULT: validator_pass={summary['validator_pass']}/{summary['cases_compared']} "
        f"allocations_exact={summary['allocations_exact']}/{summary['cases_compared']} "
        f"creative_pattern={summary['creative_pattern_match']}/{summary['cases_compared']} "
        f"ab_pattern={summary['ab_pattern_match']}/{summary['cases_compared']} "
        f"metrics_match={summary['metrics_match']}/{summary['cases_compared']}"
    )
    return 0 if summary["validator_pass"] == summary["cases_compared"] and not summary["missing_in_agent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
