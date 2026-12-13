"""Automated evaluator: audits agent traces + generated CSV per case.

Three dimensions (per problem_statement.md "evaluation.md"):
1. Evidence retrieval — brief/scopes/metrics/A-B/creatives fetched via tools
   with as_of == request.as_of, outputs match recomputation, zero
   post-as_of leakage in planner-facing evidence, creative inspection
   triggered exactly when the orchestrator's trigger requires it.
2. Reasoning & claim grounding — deterministic cross-checks of
   decision_metrics/comparisons/creative/evidence/rationale numbers
   against trace tool outputs, plus an LLM-as-judge rubric (1-5 scores)
   for qualitative rationale/creative/comparison faithfulness.
3. Decision compliance — independent validate_plan (eligibility, caps,
   guardrails, schema, Decimal budget), pending-vs-zero handling, and
   greedy-suggestion deviation / unallocated justifiability.

Outputs evaluation.md (aggregate pass rates, failure taxonomy, worst-case
audits, actionable findings) and usage_report.md (models, calls, tokens,
cache hits, latency, estimated cost, retry rates) for the audited run.
The judge uses the same LLMClient backends as the agent (env/flags);
note the independence caveat when judge and planner share a model family.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent import needs_creative_inspection  # noqa: E402
from llm_client import LLMClient, LLMError  # noqa: E402
from tools import (  # noqa: E402
    configure_dataset,
    get_ab_tests,
    get_ad_creatives,
    get_campaign_brief,
    get_eligible_scopes_and_limits,
    get_performance_metrics,
    greedy_allocation_suggestion,
    validate_plan,
)

JUDGE_VERSION = "judge-rubric-v4"
PASS, WARN, FAIL = "pass", "warn", "fail"


def _check(dim: dict, code: str, status: str, detail: str) -> None:
    dim["checks"].append({"code": code, "status": status, "detail": detail})


def _dim_status(dim: dict) -> str:
    statuses = [c["status"] for c in dim["checks"]]
    if FAIL in statuses:
        return FAIL
    if WARN in statuses:
        return WARN
    return PASS


def _tool_output(trace: dict, name: str) -> dict[str, Any] | None:
    for call in trace.get("tool_calls") or []:
        if call.get("tool") == name:
            return call.get("output")
    return None


def _tool_args(trace: dict, name: str) -> dict[str, Any] | None:
    for call in trace.get("tool_calls") or []:
        if call.get("tool") == name:
            return call.get("args") or {}
    return None


def _parse_row(row: dict[str, str]) -> dict[str, Any]:
    plan: dict[str, Any] = {"case_id": row["case_id"]}
    for key in ("allocations_json", "decision_metrics_json", "creative_recommendations_json",
                "comparisons_json", "evidence_refs_json"):
        plan[key] = json.loads(row[key]) if row.get(key) else []
    plan["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
    plan["rationale"] = row.get("rationale") or ""
    return plan


def _numbers_in(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text or "")]


def _number_present(value: float, numbers: list[float], tol: float = 0.011) -> bool:
    return any(abs(value - n) <= tol for n in numbers)


def audit_case(
    case_id: str,
    request: dict[str, str],
    plan: dict[str, Any] | None,
    trace: dict[str, Any] | None,
    judge_client: LLMClient | None = None,
    judge_cache_dir: Path | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {"checks": []}
    re_dim: dict[str, Any] = {"checks": []}
    de: dict[str, Any] = {"checks": []}
    audit: dict[str, Any] = {
        "case_id": case_id,
        "evidence": ev,
        "reasoning": re_dim,
        "decision": de,
        "judge": None,
    }
    as_of = request["as_of"]

    if trace is None:
        _check(ev, "E_TRACE_MISSING", FAIL, "no trace file for this case")
        _check(re_dim, "R_NO_TRACE", FAIL, "cannot ground claims without a trace")
        _check(de, "D_NO_TRACE", FAIL, "cannot audit decision provenance without a trace")
        audit.update(overall=FAIL)
        return audit
    if plan is None:
        _check(de, "D_ROW_MISSING", FAIL, "no output CSV row for this case")
        _check(re_dim, "R_ROW_MISSING", FAIL, "no output CSV row to ground")
        _check(ev, "E_ROW_MISSING", FAIL, "no output CSV row for this case")
        audit.update(overall=FAIL)
        return audit

    # Recomputed ground-truth tool outputs (independent of the trace).
    brief_t = get_campaign_brief(request["campaign_id"])
    scopes_t = get_eligible_scopes_and_limits(case_id, as_of)
    metrics_t = get_performance_metrics(case_id, as_of)
    ab_t = get_ab_tests(case_id, as_of)
    creatives_t = get_ad_creatives(case_id)
    greedy_t = greedy_allocation_suggestion(case_id, as_of)

    # ---- Dimension 1: evidence retrieval ----------------------------------
    if _tool_output(trace, "get_campaign_brief") is None:
        _check(ev, "E_BRIEF_MISSING", FAIL, "brief tool never called")
    else:
        out = _tool_output(trace, "get_campaign_brief")
        if out.get("campaign_id") == request["campaign_id"] and out.get("raw_text") == brief_t["raw_text"]:
            _check(ev, "E_BRIEF_OK", PASS, "brief fetched for request campaign and matches recomputation")
        else:
            _check(ev, "E_BRIEF_MISMATCH", FAIL, "trace brief does not match recomputed brief")
    for name, expected_args in [
        ("get_eligible_scopes_and_limits", {"case_id": case_id}),
        ("get_performance_metrics", {"case_id": case_id, "as_of": as_of}),
        ("get_ab_tests", {"case_id": case_id, "as_of": as_of}),
        ("get_ad_creatives", {"case_id": case_id}),
    ]:
        if _tool_output(trace, name) is None:
            _check(ev, f"E_TOOL_MISSING:{name}", FAIL, f"{name} never called")
        elif name in ("get_performance_metrics", "get_ab_tests"):
            args = _tool_args(trace, name) or {}
            if args.get("as_of") == as_of:
                _check(ev, f"E_ASOF_OK:{name}", PASS, f"{name} called with as_of={as_of}")
            else:
                _check(ev, f"E_ASOF_MISMATCH:{name}", FAIL, f"{name} as_of={args.get('as_of')!r} != request {as_of}")
    # Trace outputs vs recomputation (metrics core equality).
    trace_metrics = _tool_output(trace, "get_performance_metrics") or {}
    def _core(entries):
        return {
            (m["ad_variant_id"], m["scope"]["scope_id"]): (
                m["spend_usd"], m["qualifying_outcomes"],
                m["primary"]["value"], m["primary"]["status"],
                m["secondary"]["value"], m["secondary"]["status"], m["secondary"]["meets_limit"],
            )
            for m in entries or []
        }
    if _core(trace_metrics.get("metrics")) == _core(metrics_t["metrics"]):
        _check(ev, "E_METRICS_MATCH", PASS, "trace metrics match independent recomputation")
    else:
        _check(ev, "E_METRICS_MISMATCH", FAIL, "trace metrics differ from recomputation")
    trace_scopes = _tool_output(trace, "get_eligible_scopes_and_limits") or {}
    if {s["scope_id"] for s in trace_scopes.get("scopes") or []} == {s["scope_id"] for s in scopes_t["scopes"]}:
        _check(ev, "E_SCOPES_MATCH", PASS, "eligible scope set matches recomputation")
    else:
        _check(ev, "E_SCOPES_MISMATCH", FAIL, "trace eligible scopes differ from recomputation")
    trace_ab = _tool_output(trace, "get_ab_tests") or {}
    if {c["comparison_id"] for c in trace_ab.get("comparisons") or []} == {c["comparison_id"] for c in ab_t["comparisons"]}:
        _check(ev, "E_AB_MATCH", PASS, "A/B comparison set matches recomputation")
    else:
        _check(ev, "E_AB_MISMATCH", FAIL, "trace A/B set differs from recomputation")

    # Zero post-as_of leakage in planner-facing trace evidence.
    leak_details: list[str] = []
    for entry in trace_metrics.get("metrics") or []:
        for det in entry.get("delivery_details") or []:
            if det.get("delivery_date") and det["delivery_date"] > as_of:
                leak_details.append(f"delivery {det['delivery_id']} dated {det['delivery_date']}")
            for part in ("outcome", "secondary"):
                reported = (det.get(part) or {}).get("reported_on")
                if reported and reported > as_of:
                    leak_details.append(f"{det['delivery_id']}.{part} reported {reported}")
    for comp in trace_ab.get("comparisons") or []:
        for arm in comp.get("arms") or []:
            if arm.get("delivery_date") and arm["delivery_date"] > as_of:
                leak_details.append(f"ab arm {arm.get('delivery_id')} dated {arm['delivery_date']}")
    if leak_details:
        _check(ev, "E_LEAKAGE", FAIL, "; ".join(leak_details[:4]))
    else:
        _check(ev, "E_NO_LEAKAGE", PASS, "no delivery/report dated after as_of in trace metrics or A/B evidence")
    future_caps = [
        row["limit_id"]
        for s in (trace_scopes.get("scopes") or [])
        for row in (s.get("applicable_ad_limits") or {}).values()
        if row.get("effective_on", "") > as_of or row.get("reported_on", "") > as_of
    ]
    if future_caps:
        _check(ev, "E_FUTURE_AD_LIMIT", FAIL, f"applicable ad limits dated after as_of: {future_caps[:4]}")
    else:
        _check(ev, "E_AD_LIMITS_ASOF", PASS, "applicable ad limits all effective+reported by as_of")

    # Creative inspection trigger fidelity.
    triggered, reason, ad_ids = needs_creative_inspection(
        request, metrics_t["metrics"], ab_t["comparisons"], creatives_t["creatives"],
        as_of=as_of,
    )
    trig = trace.get("creative_inspection_trigger") or {}
    insp_call = _tool_output(trace, "inspect_creatives_for_case")
    if triggered and not trig.get("triggered"):
        _check(ev, "E_CREATIVE_TRIGGER_MISSED", FAIL, f"trigger required {ad_ids} ({reason}) but trace shows no trigger")
    elif triggered and insp_call is None:
        _check(ev, "E_CREATIVE_NOT_INSPECTED", FAIL, f"triggered for {ad_ids} but inspector never called")
    elif triggered:
        _check(ev, "E_CREATIVE_INSPECTED", PASS, f"inspection triggered and called for {ad_ids}: {reason}")
    elif trig.get("triggered"):
        _check(ev, "E_CREATIVE_UNNECESSARY", WARN, f"inspected {trig.get('ad_ids')} though trigger no longer requires it: {trig.get('reason')}")
    else:
        _check(ev, "E_CREATIVE_NOT_REQUIRED", PASS, "no creative trigger conditions present")
    # Segment evidence hygiene: inspections containing segments reported after as_of.
    insp_out = insp_call or {}
    late_segments = [
        seg["segment_report_id"]
        for ins in insp_out.get("inspections") or []
        for seg in ins.get("video_segments") or []
        if seg.get("reported_on") and seg["reported_on"] > as_of
    ]
    if late_segments:
        _check(ev, "E_SEGMENT_AFTER_ASOF", WARN, f"inspector saw video segments reported after as_of: {sorted(set(late_segments))[:4]}")

    # ---- Dimension 3 (compute early; dimension 2 cross-checks reuse it) ----
    validation = validate_plan(case_id, plan)
    if validation["valid"]:
        _check(de, "D_VALIDATOR_PASS", PASS, "independent validate_plan passes (eligibility/caps/guardrail/schema/budget/metrics)")
    else:
        for err in validation["errors"]:
            code = err.split(":")[0].strip() or "D_VALIDATOR_FAIL"
            _check(de, f"D_{code}", FAIL, err)

    # Pending vs zero handling in the emitted decision_metrics.
    pending_zero_issues: list[str] = []
    confirmed_zero = 0
    for m in plan.get("decision_metrics_json") or []:
        for part in ("primary", "secondary"):
            obj = m.get(part) or {}
            if obj.get("value") is None and obj.get("status") == "confirmed":
                pending_zero_issues.append(f"{m.get('ad_variant_id')}.{part} null-but-confirmed")
            if obj.get("value") == 0 and obj.get("status") == "confirmed":
                confirmed_zero += 1
    if pending_zero_issues:
        _check(de, "D_PENDING_ZERO", FAIL, "; ".join(pending_zero_issues[:3]))
    else:
        _check(de, "D_PENDING_ZERO_OK", PASS, f"null/0 handling consistent (confirmed-zero values present: {confirmed_zero})")

    # Unallocated justifiability vs greedy suggestion.
    def _alloc_set(allocs):
        return {
            (a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
            for a in allocs or []
            if isinstance(a, dict) and isinstance(a.get("scope"), dict)
        }

    greedy_set = _alloc_set(greedy_t["allocations"])
    plan_set = _alloc_set(plan.get("allocations_json"))
    if plan_set == greedy_set and float(plan["unallocated_budget_usd"]) == float(greedy_t["unallocated_budget_usd"]):
        _check(de, "D_GREEDY_ALIGNED", PASS, "allocations and unallocated match deterministic greedy suggestion")
    else:
        fundable = [
            m for m in metrics_t["metrics"]
            if m["primary"]["status"] == "confirmed"
            and m["secondary"]["status"] == "confirmed"
            and m["secondary"]["meets_limit"] is True
        ]
        if not plan_set and fundable:
            _check(de, "D_UNALLOCATED_UNJUSTIFIED", WARN, f"nothing allocated despite {len(fundable)} fundable pairs (greedy unallocated={greedy_t['unallocated_budget_usd']})")
        elif float(plan["unallocated_budget_usd"]) > float(greedy_t["unallocated_budget_usd"]) + 0.01:
            _check(de, "D_UNALLOCATED_ABOVE_GREEDY", WARN, f"unallocated {plan['unallocated_budget_usd']} > greedy {greedy_t['unallocated_budget_usd']}; deviation needs question justification")
        else:
            _check(de, "D_GREEDY_DEVIATION", WARN, f"allocations differ from greedy suggestion (agent={sorted(plan_set)} greedy={sorted(greedy_set)})")
    audit["validator"] = validation

    # ---- Dimension 2: claim grounding vs trace -----------------------------
    final_plan = trace.get("final_plan") or {}
    if final_plan and _plan_equal(final_plan, plan):
        _check(re_dim, "R_PLAN_EQUALS_TRACE", PASS, "CSV row equals trace final_plan")
    else:
        _check(re_dim, "R_PLAN_DIFFERS_FROM_TRACE", WARN, "CSV row differs from trace final_plan (assembly or transcription drift)")
    # decision_metrics vs trace metrics tool output (only fields the plan
    # actually emits are compared beyond the always-present core fields;
    # spend_usd/qualifying_outcomes are optional in the output contract).
    def _dm_matches(plan_entries, trace_entries) -> bool:
        p_map = {(m.get("ad_variant_id"), (m.get("scope") or {}).get("scope_id")): m for m in plan_entries or []}
        t_map = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in trace_entries or []}
        if set(p_map) != set(t_map):
            return False
        for pair, p in p_map.items():
            t = t_map[pair]
            if (p.get("primary") or {}).get("value") != t["primary"]["value"]:
                return False
            if (p.get("primary") or {}).get("status") != t["primary"]["status"]:
                return False
            for f in ("value", "status", "meets_limit"):
                if (p.get("secondary") or {}).get(f) != t["secondary"].get(f):
                    return False
            if "spend_usd" in p and p["spend_usd"] != t["spend_usd"]:
                return False
            if "qualifying_outcomes" in p and p["qualifying_outcomes"] != t["qualifying_outcomes"]:
                return False
        return True

    if _dm_matches(plan.get("decision_metrics_json"), trace_metrics.get("metrics")) and plan.get("decision_metrics_json"):
        _check(re_dim, "R_METRICS_GROUNDED", PASS, "decision_metrics match trace metrics on emitted fields")
    elif _dm_matches(plan.get("decision_metrics_json"), trace_metrics.get("metrics")):
        _check(re_dim, "R_METRICS_GROUNDED", WARN, "decision_metrics empty (no eligible metric entries)")
    else:
        _check(re_dim, "R_METRICS_MISMATCH", FAIL, "decision_metrics differ from trace metrics tool output")
    # evidence_refs allowed-source check (reconstructed from trace outputs)
    allowed: set[str] = {case_id, request["campaign_id"]}
    for s in (trace_scopes.get("scopes") or []) + (trace_scopes.get("ineligible_scopes") or []):
        allowed.add(s["scope_id"])
        for row in s.get("ad_limits_all") or []:
            allowed.add(row["limit_id"])
    # Ineligible-scope trap evidence is legitimately citable (the agent packet
    # includes ineligible delivery summaries): allow their delivery/report
    # ids and ad-limit ids via recomputation.
    try:
        from tools._db import deliveries_for_scope, fetchall as _fetchall

        for s in trace_scopes.get("ineligible_scopes") or []:
            for delivery in deliveries_for_scope(s["scope_id"]):
                allowed.add(delivery["delivery_id"])
                for table, idcol in (("outcome_reports.sqlite", "report_id"), ("secondary_reports.sqlite", "report_id")):
                    for r in _fetchall(table, f"SELECT {idcol} FROM {table.split('.')[0]} WHERE delivery_id = ?", (delivery["delivery_id"],)):
                        allowed.add(r[idcol])
            for r in _fetchall(
                "ad_limits.sqlite",
                "SELECT limit_id FROM ad_limits WHERE scope_id = ?",
                (s["scope_id"],),
            ):
                allowed.add(r["limit_id"])
    except Exception:
        pass
    # Mirror validate_plan: client deliveries/limits/comparisons/reports are
    # case-scoped; peer scopes (case_id IS NULL), peer deliveries/segments,
    # and catalog ads remain globally citable as benchmarks.
    try:
        from tools._db import fetchall as _fetchall2

        _case_scope_ids = [s["scope_id"] for s in scopes_t["scopes"] + scopes_t["ineligible_scopes"]]
        _case_deliv_ids: list[str] = []
        if _case_scope_ids:
            _sph = ",".join("?" * len(_case_scope_ids))
            for _row in _fetchall2("delivery_report.sqlite", f"SELECT delivery_id, ad_id FROM delivery_report WHERE scope_id IN ({_sph})", tuple(_case_scope_ids)):
                _case_deliv_ids.append(_row["delivery_id"])
                allowed.add(_row["delivery_id"])
                allowed.add(_row["ad_id"])
            for _row in _fetchall2("ad_limits.sqlite", f"SELECT limit_id FROM ad_limits WHERE scope_id IN ({_sph})", tuple(_case_scope_ids)):
                allowed.add(_row["limit_id"])
        _peer_scopes = [_row["scope_id"] for _row in _fetchall2("case_scopes.sqlite", "SELECT scope_id FROM case_scopes WHERE case_id IS NULL")]
        allowed.update(_peer_scopes)
        _seg_deliv_ids = list(_case_deliv_ids)
        if _peer_scopes:
            _pph = ",".join("?" * len(_peer_scopes))
            for _row in _fetchall2("delivery_report.sqlite", f"SELECT delivery_id, ad_id FROM delivery_report WHERE scope_id IN ({_pph})", tuple(_peer_scopes)):
                allowed.add(_row["delivery_id"])
                allowed.add(_row["ad_id"])
                _seg_deliv_ids.append(_row["delivery_id"])
        if _case_deliv_ids:
            _cph = ",".join("?" * len(_case_deliv_ids))
            for _row in _fetchall2("ab_tests.sqlite", f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({_cph})", tuple(_case_deliv_ids)):
                allowed.add(_row["comparison_id"])
        if _seg_deliv_ids:
            _sgph = ",".join("?" * len(_seg_deliv_ids))
            for _row in _fetchall2("video_segment_metrics.sqlite", f"SELECT segment_report_id FROM video_segment_metrics WHERE delivery_id IN ({_sgph})", tuple(_sgph)):
                allowed.add(_row["segment_report_id"])
        for _row in _fetchall2("ads.sqlite", "SELECT ad_id FROM ads"):
            allowed.add(_row["ad_id"])
    except Exception:
        pass
    for entry in trace_metrics.get("metrics") or []:
        allowed.add(entry["ad_variant_id"])
        for det in entry.get("delivery_details") or []:
            allowed.add(det["delivery_id"])
            for part in ("outcome", "secondary"):
                rid = (det.get(part) or {}).get("report_id")
                if rid:
                    allowed.add(rid)
    for comp in trace_ab.get("comparisons") or []:
        allowed.add(comp["comparison_id"])
        for arm in comp.get("arms") or []:
            allowed.add(arm["delivery_id"])
            allowed.add(arm.get("ad_variant_id"))
    for ins in insp_out.get("inspections") or []:
        if ins.get("ad_id"):
            allowed.add(ins["ad_id"])
        for seg in ins.get("video_segments") or []:
            if seg.get("segment_report_id"):
                allowed.add(seg["segment_report_id"])
    unknown_refs = [
        r["source_id"] for r in plan.get("evidence_refs_json") or []
        if isinstance(r, dict) and r.get("source_id") not in allowed
    ]
    if unknown_refs:
        _check(re_dim, "R_EVIDENCE_UNKNOWN_SOURCE", FAIL, f"evidence source_ids not in trace evidence: {sorted(set(unknown_refs))[:5]}")
    elif plan.get("evidence_refs_json"):
        _check(re_dim, "R_EVIDENCE_SOURCES_OK", PASS, "all evidence source_ids trace to tool outputs")
    else:
        _check(re_dim, "R_EVIDENCE_EMPTY", WARN, "evidence_refs_json is empty")
    # comparisons grounding (ids/arms deterministic; finding numbers warn-level)
    ab_by_id = {c["comparison_id"]: c for c in ab_t["comparisons"]}
    comp_issues: list[str] = []
    for entry in plan.get("comparisons_json") or []:
        if entry.get("status") == "analyzed":
            comp = ab_by_id.get(entry.get("comparison_id"))
            if comp is None:
                comp_issues.append(f"analyzed comparison {entry.get('comparison_id')} not in trace A/B output")
            elif set(entry.get("arms") or []) != {a["arm_id"] for a in comp["arms"]}:
                comp_issues.append(f"{entry.get('comparison_id')} arms {entry.get('arms')} != trace arms")
    if comp_issues:
        _check(re_dim, "R_COMPARISON_IDS", FAIL, "; ".join(comp_issues[:3]))
    elif plan.get("comparisons_json"):
        _check(re_dim, "R_COMPARISON_IDS_OK", PASS, "comparison ids/arms match trace A/B output")
    # creative grounding (ad exists in trace creatives/inspections)
    creative_ads = {c["ad_variant_id"] for c in creatives_t["creatives"]}
    insp_ads = {i.get("ad_id") for i in insp_out.get("inspections") or []}
    creative_issues = [
        f"creative ad {c.get('ad_variant_id')} not in trace creatives"
        for c in plan.get("creative_recommendations_json") or []
        if c.get("ad_variant_id") is not None and c.get("ad_variant_id") not in creative_ads
    ]
    if creative_issues:
        _check(re_dim, "R_CREATIVE_AD_UNKNOWN", FAIL, "; ".join(creative_issues[:3]))
    elif plan.get("creative_recommendations_json"):
        uninspected = [
            c.get("ad_variant_id")
            for c in plan.get("creative_recommendations_json") or []
            if c.get("ad_variant_id") and insp_ads and c.get("ad_variant_id") not in insp_ads
        ]
        if uninspected:
            _check(re_dim, "R_CREATIVE_NOT_INSPECTED", WARN, f"creative recs for ads never inspected: {uninspected}")
        else:
            _check(re_dim, "R_CREATIVE_ADS_OK", PASS, "creative recommendation ads exist in trace creatives")
    # rationale numbers grounding (warn-level heuristic): only money/percent
    # claims are grounding-critical. Identifier numbers (ad_76, scope_113),
    # dates, and timestamps are stripped first; legitimate derived values
    # (plan totals, allocation amounts, 100-x complements for >= metrics)
    # are allowed. Plain counts/dates in prose are not flagged.
    packet_numbers: list[float] = []
    def _collect_numbers(obj: Any) -> None:
        if isinstance(obj, dict):
            for v in obj.values():
                _collect_numbers(v)
        elif isinstance(obj, list):
            for v in obj:
                _collect_numbers(v)
        elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
            packet_numbers.append(float(obj))
    _collect_numbers(metrics_t)
    _collect_numbers(greedy_t)
    _collect_numbers(scopes_t)
    packet_numbers += [float(request["budget_usd"]), float(request["secondary_limit_pct"])]
    # Numbers stated in the question itself (test prices, per-arm minimums,
    # thresholds) are legitimate rationale inputs.
    _q = request.get("question") or ""
    packet_numbers += [float(x) for x in re.findall(r"\$\s*(-?\d+(?:\.\d+)?)", _q)]
    packet_numbers += [float(x) for x in re.findall(r"(-?\d+(?:\.\d+)?)\s*%", _q)]
    packet_numbers += [float(x) for x in re.findall(r"at least\s+(-?\d+(?:\.\d+)?)", _q, re.IGNORECASE)]
    for a in plan.get("allocations_json") or []:
        if isinstance(a, dict) and isinstance(a.get("allocation_usd"), (int, float)):
            packet_numbers.append(float(a["allocation_usd"]))
    packet_numbers.append(float(plan.get("unallocated_budget_usd") or 0))
    packet_numbers += [100.0 - n for n in list(packet_numbers) if 0 <= n <= 100]
    # Legitimate derived differences, pairwise sums (multi-scope totals),
    # quotients rounded to 2dp, and basic spend/outcome/valuation products.
    _uniq = sorted(set(packet_numbers))
    _bounded = [x for x in _uniq if abs(x) <= 100000][:120]
    packet_numbers += [round(a - b, 2) for a in _bounded for b in _bounded if a > b]
    packet_numbers += [round(a + b, 2) for a in _bounded for b in _bounded]
    packet_numbers += [round(a / b, 2) for a in _bounded for b in _bounded if b not in (0, 0.0)]
    packet_numbers += [
        round(a * b, 2)
        for a in _bounded
        for b in _bounded
        if abs(a) <= 10000 and abs(b) <= 10000
    ]
    rationale_text = plan.get("rationale") or ""
    cleaned = re.sub(r"\b(ad|scope|delivery|case|campaign|outcome-report|secondary-report|video-segment|ad-limit)_\d+\b", " ", rationale_text)
    cleaned = re.sub(r"\d{4}-\d{2}-\d{2}", " ", cleaned)
    cleaned = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", cleaned)
    money_numbers = [float(x) for x in re.findall(r"\$\s*(-?\d+(?:\.\d+)?)", cleaned)]
    pct_numbers = [float(x) for x in re.findall(r"(-?\d+(?:\.\d+)?)\s*%", cleaned)]
    unmatched = [n for n in money_numbers + pct_numbers if not _number_present(n, packet_numbers)]
    if unmatched:
        _check(re_dim, "R_RATIONALE_NUMBERS", WARN, f"rationale money/percent numbers not found in tool outputs/packet: {unmatched[:6]}")
    else:
        _check(re_dim, "R_RATIONALE_NUMBERS_OK", PASS, "rationale money/percent numbers all trace to packet/tool values")

    # LLM-as-judge (qualitative grounding)
    if judge_client is not None:
        judge = _run_judge(
            case_id, request, plan, trace, metrics_t, ab_t, insp_out, judge_client, judge_cache_dir,
            scopes_t=scopes_t, greedy_t=greedy_t, validation=validation,
        )
        audit["judge"] = judge
        if judge.get("error"):
            _check(re_dim, "R_JUDGE_ERROR", WARN, f"judge unavailable: {judge['error'][:200]}")
        else:
            scores = [judge.get(k) for k in ("rationale_score", "evidence_score")]
            if judge.get("creative_score") is not None:
                scores.append(judge["creative_score"])
            if judge.get("comparison_score") is not None:
                scores.append(judge["comparison_score"])
            numeric = [s for s in scores if isinstance(s, (int, float))]
            if judge.get("verdict") == "fail" or (numeric and min(numeric) <= 2):
                _check(re_dim, "R_JUDGE_FAIL", FAIL, f"judge verdict={judge.get('verdict')} scores={ {k: judge.get(k) for k in ('rationale_score','creative_score','comparison_score','evidence_score')} } findings={judge.get('findings')[:3]}")
            elif judge.get("verdict") == "warn" or (numeric and min(numeric) <= 3):
                _check(re_dim, "R_JUDGE_WARN", WARN, f"judge verdict={judge.get('verdict')} scores={ {k: judge.get(k) for k in ('rationale_score','creative_score','comparison_score','evidence_score')} } findings={judge.get('findings')[:3]}")
            else:
                _check(re_dim, "R_JUDGE_PASS", PASS, f"judge pass scores={ {k: judge.get(k) for k in ('rationale_score','creative_score','comparison_score','evidence_score')} }")

    audit["evidence_status"] = _dim_status(ev)
    audit["reasoning_status"] = _dim_status(re_dim)
    audit["decision_status"] = _dim_status(de)
    statuses = [audit["evidence_status"], audit["reasoning_status"], audit["decision_status"]]
    audit["overall"] = FAIL if FAIL in statuses else WARN if WARN in statuses else PASS
    audit["trace_meta"] = {
        "backend": trace.get("backend"),
        "model": trace.get("model"),
        "prompt_version": trace.get("prompt_version"),
        "retries": trace.get("retries"),
        "token_totals": trace.get("token_totals") or {},
        "status": trace.get("status"),
        "llm_calls": trace.get("llm_calls") or [],
        "trigger": trace.get("creative_inspection_trigger") or {},
    }
    return audit


def _plan_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    keys = ["allocations_json", "decision_metrics_json", "creative_recommendations_json",
            "comparisons_json", "evidence_refs_json", "rationale"]
    return all(a.get(k) == b.get(k) for k in keys) and float(a.get("unallocated_budget_usd") or 0) == float(b.get("unallocated_budget_usd") or 0)


JUDGE_SYSTEM = """You are an evaluator judge auditing ONE marketing-campaign plan against its evidence packet. Score 1-5 (5=fully faithful). Be strict about invented numbers, wrong pending/zero handling, unsupported creative claims, and A/B findings that misstate arm results. Do not reward confident prose over evidence.

CALIBRATION (important — deterministic facts are given, do not re-derive them):
- The packet includes eligible_scopes with max_spend_usd caps, applicable_ad_caps, the greedy_allocation_suggestion, and the validator result. Caps are MAXIMA to fill greedily (a fundable pair is normally filled to its cap room); an allocation differing from historical spend_usd is NOT a violation, and historical spend is never a cap. Never claim a cap breach unless the amount exceeds the packet's stated cap value for that scope/ad.
- Reserve scores 1-2 for MATERIAL misstatements (wrong funded pair justification, invented metric/cap numbers, claiming a pending result is confirmed or zero, missing the question's central requested calculation). A missing supplementary figure, an unqualified superlative ("best" without "among those meeting the limit"), or brevity on a secondary requested detail is at most a 3 (warn), not a fail.
- Verify every number you cite in findings against packet values first; if a value is not in the packet, say so rather than inventing it.
- Inspection weaknesses alone (e.g. missing branding in an image) do not by themselves require a creative_recommendation; creative_score is null when the plan has none and the question does not ask for an edit/test. Likewise comparison_score is null when no comparison is warranted.
- request.decision_deadline and request.as_of in the packet are authoritative dates; never claim a date is invented if it matches either field. Use packet.allocation_cap_audit for cap claims about funded pairs instead of re-deriving caps from spend.

Return ONLY JSON: {"rationale_score": int, "creative_score": int|null, "comparison_score": int|null, "evidence_score": int, "verdict": "pass"|"warn"|"fail", "findings": [short strings]}.
- rationale_score: does the rationale faithfully explain goal, funded pairs vs primary metric, secondary limit, caps/budget/unallocated, and pending items? Any invented or misstated number = low score.
- creative_score: null if the plan has no creative_recommendations AND none is warranted; otherwise specificity/grounding of element, reference (timestamp/copy quote), and proposed change vs inspection evidence.
- comparison_score: null if no comparisons warranted; otherwise analyzed findings must cover BOTH arms' primary+secondary vs limit, proposed designs must state varied/held_fixed/decision_rule with thresholds.
- evidence_score: are evidence_refs specific (right reports for the claims) rather than generic?
- verdict: fail if any score <=2 or a material misstatement; warn if any score ==3; else pass."""


def _allocation_cap_audit(plan: dict[str, Any], scopes_t: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Deterministic per-pair cap facts for the judge (prevents cap hallucinations)."""
    caps = {
        s["scope_id"]: {
            "scope_cap": s.get("max_spend_usd"),
            "ad_caps": {
                ad: row.get("max_spend_usd")
                for ad, row in (s.get("applicable_ad_limits") or {}).items()
            },
        }
        for s in (scopes_t or {}).get("scopes") or []
    }
    totals: dict[tuple[str, str], float] = {}
    for a in plan.get("allocations_json") or []:
        if isinstance(a, dict) and isinstance(a.get("scope"), dict):
            key = (a.get("ad_variant_id"), a["scope"].get("scope_id"))
            totals[key] = totals.get(key, 0.0) + float(a.get("allocation_usd") or 0)
    out = []
    for (ad_id, scope_id), total in sorted(totals.items()):
        info = caps.get(scope_id or "", {})
        out.append(
            {
                "ad_variant_id": ad_id,
                "scope_id": scope_id,
                "allocated_total_usd": total,
                "scope_cap_usd": info.get("scope_cap"),
                "applicable_ad_cap_usd": (info.get("ad_caps") or {}).get(ad_id),
            }
        )
    return out


def _compact_judge_packet(packet: dict[str, Any], max_chars: int = 30000) -> str:
    """Serialize judge packet within ``max_chars`` as valid JSON without truncating critical fields."""
    raw = json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw

    import copy

    p = copy.deepcopy(packet)
    # 1. Compact creative_inspections prose.
    for ins in p.get("creative_inspections") or []:
        inner = ins.get("inspection")
        if isinstance(inner, dict):
            ins["inspection"] = {
                k: inner[k]
                for k in ("copy_summary", "cta_meaning", "visible_text", "opening_description", "strengths", "weaknesses", "timestamp_refs")
                if k in inner
            }
    raw = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw

    # 2. Compact ab_tests prose and excluded arm details.
    for comp in p.get("ab_tests") or []:
        comp["changed_elements"] = [str(c)[:200] for c in comp.get("changed_elements") or []]
        comp["held_fixed_texts"] = [str(h)[:200] for h in comp.get("held_fixed_texts") or []]
        if "excluded_arms" in comp:
            comp["excluded_arms"] = len(comp["excluded_arms"])
        for arm in comp.get("arms") or []:
            if isinstance(arm, dict) and arm.get("assignment_method"):
                arm["assignment_method"] = str(arm["assignment_method"])[:180]
    raw = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw

    # 3. Drop verbose greedy ranking/skipped lists (preserve allocations, headroom, funded_totals).
    greedy = p.get("greedy_allocation_suggestion")
    if isinstance(greedy, dict):
        greedy.pop("ranking", None)
        greedy.pop("skipped_no_room", None)
    raw = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw

    # 4. Compact fundable_metrics and eligible_scopes redundant keys.
    for m in p.get("fundable_metrics") or []:
        if isinstance(m.get("secondary"), dict):
            m["secondary"] = {
                k: m["secondary"][k]
                for k in ("value", "status", "meets_limit", "numerator", "denominator")
                if k in m["secondary"]
            }
        if isinstance(m.get("primary"), dict):
            m["primary"] = {k: m["primary"][k] for k in ("value", "status") if k in m["primary"]}
    raw = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw

    # 5. Trim bulky decision_metrics_json inside plan while keeping request,
    # validator_result, allocation_cap_audit, allocations_json, rationale, etc. intact.
    if isinstance(p.get("plan"), dict) and p["plan"].get("decision_metrics_json"):
        p["plan"]["decision_metrics_json"] = f"[{len(p['plan']['decision_metrics_json'])} entries omitted for judge size cap]"
    raw = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw

    # 6. Last resort: drop creative_inspections details and extra fundable_metrics entries.
    p["creative_inspections"] = [i.get("ad_id") for i in (p.get("creative_inspections") or [])]
    raw = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= max_chars:
        return raw
    p["fundable_metrics"] = (p.get("fundable_metrics") or [])[:15]
    return json.dumps(p, ensure_ascii=False, separators=(",", ":"))


def _run_judge(case_id, request, plan, trace, metrics_t, ab_t, insp_out, client: LLMClient, cache_dir: Path | None,
               scopes_t: dict[str, Any] | None = None, greedy_t: dict[str, Any] | None = None,
               validation: dict[str, Any] | None = None) -> dict[str, Any]:
    packet = {
        "request": dict(request),
        "plan": plan,
        "eligible_scopes": [
            {
                "scope_id": s["scope_id"], "region": s.get("region"), "country": s.get("country"),
                "max_spend_usd": s.get("max_spend_usd"),
                "applicable_ad_caps": {
                    ad: row.get("max_spend_usd")
                    for ad, row in (s.get("applicable_ad_limits") or {}).items()
                },
            }
            for s in (scopes_t or {}).get("scopes") or []
        ],
        "greedy_allocation_suggestion": greedy_t,
        "allocation_cap_audit": _allocation_cap_audit(plan, scopes_t),
        "validator_result": {
            "valid": (validation or {}).get("valid"),
            "errors": (validation or {}).get("errors"),
        },
        "fundable_metrics": [
            {
                "ad_variant_id": m["ad_variant_id"], "scope_id": m["scope"]["scope_id"],
                "spend_usd": m["spend_usd"], "qualifying_outcomes": m["qualifying_outcomes"],
                "primary": m["primary"], "secondary": m["secondary"],
            }
            for m in metrics_t["metrics"]
        ],
        "ab_tests": ab_t["comparisons"],
        "creative_inspections": [
            {"ad_id": i.get("ad_id"), "inspection": i.get("inspection"), "frame_timestamps_s": i.get("frame_timestamps_s")}
            for i in insp_out.get("inspections") or []
        ],
    }
    cache_key = hashlib.sha256(
        json.dumps({"judge": JUDGE_VERSION, "case": case_id, "plan": plan}, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    cache_path = (cache_dir / f"{case_id}-{cache_key}.json") if cache_dir else None
    if cache_path and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            cached["cache_hit"] = True
            return cached
        except Exception:
            pass
    packet_json = _compact_judge_packet(packet, max_chars=30000)
    messages = [
        {"role": "system", "content": JUDGE_SYSTEM},
        {"role": "user", "content": "Audit packet (JSON):\n" + packet_json + "\nReturn ONLY the JSON object."},
    ]
    try:
        result, llm_result = client.chat_json(messages, model=client.model_for(False))
    except LLMError as exc:
        # Retry once after a pause (transient provider/rate errors).
        time.sleep(15)
        try:
            result, llm_result = client.chat_json(messages, model=client.model_for(False))
        except LLMError as exc2:
            return {"error": str(exc2)[:300], "cache_hit": False, "usage": {}, "latency_s": 0.0}
    if not isinstance(result, dict):
        return {"error": "judge reply not a JSON object", "cache_hit": False, "usage": {}, "latency_s": 0.0}
    judge = {
        "rationale_score": result.get("rationale_score"),
        "creative_score": result.get("creative_score"),
        "comparison_score": result.get("comparison_score"),
        "evidence_score": result.get("evidence_score"),
        "verdict": result.get("verdict"),
        "findings": result.get("findings") or [],
        "model": llm_result.model,
        "backend": llm_result.backend,
        "usage": llm_result.usage,
        "latency_s": round(llm_result.latency_s, 3),
        "cache_hit": False,
    }
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(".tmp.json")
        tmp.write_text(json.dumps(judge, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(cache_path)
    return judge


# ---------------------------------------------------------------- reports

def _status_counts(audits: list[dict[str, Any]], dim: str) -> dict[str, int]:
    counts = {PASS: 0, WARN: 0, FAIL: 0}
    for a in audits:
        counts[a.get(f"{dim}_status", FAIL)] = counts.get(a.get(f"{dim}_status", FAIL), 0) + 1
    return counts


def _taxonomy(audits: list[dict[str, Any]]) -> list[tuple[str, int, list[str]]]:
    counter: dict[str, list[str]] = {}
    for a in audits:
        for dim_name in ("evidence", "reasoning", "decision"):
            for check in a[dim_name]["checks"]:
                if check["status"] != PASS:
                    counter.setdefault(check["code"], []).append(a["case_id"])
    return sorted(((code, len(cases), cases) for code, cases in counter.items()), key=lambda x: -x[1])


ACTION_HINTS = [
    ("E_LEAKAGE", "Filter every tool output at as_of inside the tool layer (never let post-cutoff rows reach the packet); add a leakage regression test."),
    ("E_ASOF", "Always call metrics/A-B tools with the request as_of; never a run-global date."),
    ("E_CREATIVE_NOT_INSPECTED", "Wire the trigger decision to the inspector call unconditionally when triggered."),
    ("E_SEGMENT_AFTER_ASOF", "Filter video segments by reported_on <= as_of in the inspector prompt/cache key."),
    ("R_METRICS", "Assemble decision_metrics solely from tool outputs (already deterministic); investigate any manual transcription path."),
    ("R_EVIDENCE_UNKNOWN_SOURCE", "Restrict evidence_refs to packet allowed_source_ids; validate before assembly."),
    ("R_CREATIVE", "Only recommend creatives for inspected ads; quote inspection references."),
    ("R_JUDGE", "Tighten planner prompt rules named in judge findings; re-check rationale number grounding."),
    ("D_SCOPE_CAP", "Use the greedy allocator suggestion (cumulative caps) instead of free-form amounts."),
    ("D_AD_CAP", "Use the greedy allocator suggestion (cumulative caps) instead of free-form amounts."),
    ("D_GUARDRAIL", "Fund only primary-confirmed + secondary-confirmed-meets pairs (fundable_now)."),
    ("D_GREEDY_DEVIATION", "Default to greedy_allocation_suggestion; deviations need an explicit question instruction."),
    ("D_UNALLOCATED", "Follow greedy fill order (efficiency-ranked, fill to cap room) before leaving budget unallocated."),
    ("CREATIVE_MISSING", "When a proposed test varies a creative element, emit the matching creative recommendation."),
    ("D_BUDGET", "Recompute unallocated deterministically (already done in assembly); check planner amount parsing."),
    ("SCHEMA", "Keep planner output on the JSON schema; feed exact validator errors back (retry loop)."),
]


def render_evaluation(audits, meta: dict[str, Any]) -> str:
    total = len(audits) or 1
    lines: list[str] = []
    lines.append("# Evaluation Report — Campaign Agent Audit\n")
    lines.append(f"- Generated: {meta['generated_at']}")
    lines.append(f"- Requests file: `{meta['requests_path']}` ({meta['n_requests']} cases)")
    lines.append(f"- Agent output CSV: `{meta['output_path']}`")
    lines.append(f"- Traces dir: `{meta['traces_path']}`")
    lines.append(f"- Evaluator: deterministic checks + LLM-as-judge ({JUDGE_VERSION}, mode={meta['judge_mode']}, backend={meta.get('judge_backend') or 'n/a'}, model={meta.get('judge_model') or 'n/a'})")
    if meta.get("judge_backend"):
        lines.append("- Judge independence note: judge and planner may share a model family; treat qualitative scores as a consistency audit, not an independent human review.")
    lines.append("")
    lines.append("## Aggregate pass rates\n")
    lines.append("| Dimension | pass | warn | fail | pass rate |")
    lines.append("| --- | --- | --- | --- | --- |")
    for dim, label in [("evidence", "1. Evidence retrieval"), ("reasoning", "2. Reasoning & claim grounding"), ("decision", "3. Decision & constraints"), ("overall", "Overall case verdict")]:
        if dim == "overall":
            counts: dict[str, int] = {PASS: 0, WARN: 0, FAIL: 0}
            for a in audits:
                counts[a["overall"]] = counts.get(a["overall"], 0) + 1
        else:
            counts = _status_counts(audits, dim)
        lines.append(
            f"| {label} | {counts.get(PASS,0)} | {counts.get(WARN,0)} | {counts.get(FAIL,0)} | {counts.get(PASS,0)/total:.1%} |"
        )
    judge_done = [a for a in audits if a.get("judge") and not a["judge"].get("error")]
    if judge_done:
        def _avg(key):
            vals = [a["judge"][key] for a in judge_done if isinstance(a["judge"].get(key), (int, float))]
            return sum(vals) / len(vals) if vals else float("nan")
        lines.append("")
        lines.append(f"LLM-judge means over {len(judge_done)} judged cases: rationale {_avg('rationale_score'):.2f}/5 · "
                     f"creative {_avg('creative_score'):.2f}/5 · comparisons {_avg('comparison_score'):.2f}/5 · evidence {_avg('evidence_score'):.2f}/5")
    lines.append("")
    lines.append("## Failure taxonomy (warn+fail checks)\n")
    taxonomy = _taxonomy(audits)
    if taxonomy:
        lines.append("| Code | Count | Cases |")
        lines.append("| --- | --- | --- |")
        for code, n, cases in taxonomy:
            shown = ", ".join(cases[:8]) + (f" (+{len(cases)-8} more)" if len(cases) > 8 else "")
            lines.append(f"| `{code}` | {n} | {shown} |")
    else:
        lines.append("No warn/fail checks recorded.")
    lines.append("")
    lines.append("## Per-case verdicts\n")
    lines.append("| Case | Evidence | Reasoning | Decision | Overall | Retries | Judge (rat/crea/comp/evid) |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for a in audits:
        j = a.get("judge") or {}
        def _s(key):
            v = j.get(key)
            return str(v) if isinstance(v, (int, float)) else "–"
        retries = (a.get("trace_meta") or {}).get("retries")
        lines.append(
            f"| {a['case_id']} | {a['evidence_status']} | {a['reasoning_status']} | {a['decision_status']} | {a['overall']} | {retries if retries is not None else '–'} | {_s('rationale_score')}/{_s('creative_score')}/{_s('comparison_score')}/{_s('evidence_score')} |"
        )
    lines.append("")
    lines.append("## Worst / edge-case audits\n")
    def _severity(a):
        score = 0
        if a["overall"] == FAIL:
            score += 100
        elif a["overall"] == WARN:
            score += 10
        for dim in ("evidence", "reasoning", "decision"):
            score += 5 * sum(1 for c in a[dim]["checks"] if c["status"] == FAIL)
            score += sum(1 for c in a[dim]["checks"] if c["status"] == WARN)
        j = a.get("judge") or {}
        vals = [j.get(k) for k in ("rationale_score", "creative_score", "comparison_score", "evidence_score") if isinstance(j.get(k), (int, float))]
        if vals:
            score += max(0, (3 - min(vals)) * 10)
        if not [
            alloca for alloca in ((a.get("validator") or {}).get("checks") or {}).get("pair_totals_usd", {}).items()
        ]:
            score += 3  # empty-allocation edge cases are interesting even when correct
        return -score

    worst = sorted(audits, key=_severity)[:8]
    for a in worst:
        if a["overall"] == PASS and not any(c["status"] != PASS for d in ("evidence", "reasoning", "decision") for c in a[d]["checks"]):
            continue
        lines.append(f"### {a['case_id']} — overall: {a['overall']}\n")
        for dim in ("evidence", "reasoning", "decision"):
            bad = [c for c in a[dim]["checks"] if c["status"] != PASS]
            if bad:
                lines.append(f"- **{dim}** ({a[f'{dim}_status']}):")
                for c in bad:
                    lines.append(f"  - `{c['code']}` [{c['status']}]: {c['detail']}")
        j = a.get("judge")
        if j and not j.get("error"):
            lines.append(f"- Judge scores rationale={j.get('rationale_score')} creative={j.get('creative_score')} comparison={j.get('comparison_score')} evidence={j.get('evidence_score')} verdict={j.get('verdict')}")
            for finding in (j.get("findings") or [])[:5]:
                lines.append(f"  - judge: {finding}")
        elif j and j.get("error"):
            lines.append(f"- Judge unavailable: {j['error'][:200]}")
        lines.append("")
    # Explicit edge cases even when passing: empty allocations + pending-heavy.
    edge_cases = []
    for a in audits:
        checks = a.get("validator") or {}
        pair_totals = (checks.get("checks") or {}).get("pair_totals_usd") or {}
        if not pair_totals:
            edge_cases.append((a, "empty allocation (full budget unallocated)"))
    if edge_cases:
        lines.append("### Edge cases: empty allocations\n")
        for a, note in edge_cases:
            lines.append(f"- `{a['case_id']}` — {note}; overall {a['overall']}; decision checks: "
                         + "; ".join(c["code"] for c in a["decision"]["checks"] if c["status"] != PASS) or "none")
        lines.append("")
    lines.append("## Actionable findings\n")
    seen_actions: list[str] = []
    codes = {code for code, _, _ in taxonomy}
    for prefix, action in ACTION_HINTS:
        if any(prefix in code for code in codes):
            seen_actions.append(f"- [{prefix}] {action}")
    judge_scores = [
        a["judge"].get(k)
        for a in audits if a.get("judge")
        for k in ("rationale_score", "creative_score", "comparison_score", "evidence_score")
        if isinstance(a["judge"].get(k), (int, float))
    ]
    if judge_scores and sum(judge_scores) / len(judge_scores) < 4.0:
        seen_actions.append("- [R_JUDGE] Mean judge score < 4/5: review low-scoring cases above and tighten planner prompt rules named in judge findings before the next run.")
    if not seen_actions:
        seen_actions.append("- No systemic deterministic failures found. Remaining risk is concentrated in scored-only question structures (reservations/projections/priced tests) not exercised by this run; prefer the greedy suggestion and question-override rules already in the planner prompt.")
    lines.extend(seen_actions)
    lines.append("")
    lines.append("## Methodology & limitations\n")
    lines.append("- Deterministic checks recompute brief/scopes/metrics/A-B/creatives/greedy suggestion independently from the SQLite/CSV stores and compare against trace tool outputs and the CSV row; `validate_plan` re-audits eligibility, cumulative caps, guardrails, schema, and Decimal-exact budget.")
    lines.append("- Leakage is checked on planner-facing trace evidence (delivery dates, reported_on, A/B arm dates, applicable ad-limit dates). Raw tool outputs may contain transparency-only rows (e.g. all ad-limit snapshots, unfiltered video segments); segment rows reported after as_of inside inspections are warn-level hygiene flags.")
    lines.append("- The LLM judge scores qualitative faithfulness only; all hard constraints are decided by deterministic checks. Judge rationales can be wrong — spot-check warn/fail cases against the trace before changing the agent.")
    lines.append("- Greedy-deviation and unallocated warnings are heuristic: a deviation is legitimate when the request question specifies a different structure, which the judge dimension should confirm.")
    return "\n".join(lines) + "\n"


def render_usage(audits, meta: dict[str, Any]) -> str:
    cases = len(audits) or 1
    # Agent usage from traces.
    agent_calls: list[dict[str, Any]] = []
    for a in audits:
        for call in (a.get("trace_meta") or {}).get("llm_calls") or []:
            agent_calls.append({**call, "case_id": a["case_id"]})
    planner_calls = [c for c in agent_calls if str(c.get("purpose", "")).startswith("planner")]
    inspector_calls = [c for c in agent_calls if str(c.get("purpose", "")).startswith("creative_inspection")]
    judge_calls = [a["judge"] for a in audits if a.get("judge") and not a["judge"].get("error")]
    judge_fresh = [j for j in judge_calls if not j.get("cache_hit")]

    def _sum_tokens(calls, key):
        total = 0
        for c in calls:
            usage = (c.get("usage") or {}) if isinstance(c, dict) else {}
            v = usage.get(key)
            if isinstance(v, (int, float)):
                total += int(v)
        return total

    def _sum_latency(calls):
        return sum(float(c.get("latency_s") or 0) for c in calls if isinstance(c, dict))

    def _by_model(calls):
        grouped: dict[str, dict[str, int]] = {}
        for c in calls:
            model = c.get("model") or (
                f"{c.get('backend')}-config-default" if c.get("backend") else "(inspector, backend not recorded)"
            )
            usage = c.get("usage") or {}
            g = grouped.setdefault(model, {"calls": 0, "input": 0, "output": 0})
            g["calls"] += 1
            g["input"] += int(usage.get("input_tokens") or 0)
            g["output"] += int(usage.get("output_tokens") or 0)
        return grouped

    price_in = float(meta.get("price_input_per_million") or 0)
    price_out = float(meta.get("price_output_per_million") or 0)

    def _cost(calls):
        return _sum_tokens(calls, "input_tokens") / 1e6 * price_in + _sum_tokens(calls, "output_tokens") / 1e6 * price_out

    insp_attempts = sum(
        len(((a.get("trace_meta") or {}).get("trigger") or {}).get("ad_ids") or [])
        for a in audits
    )
    insp_hits = sum(
        int(((a.get("trace_meta") or {}).get("trigger") or {}).get("cache_hits") or 0)
        for a in audits
    )
    retries_total = sum(int((a.get("trace_meta") or {}).get("retries") or 0) for a in audits)
    lines: list[str] = []
    lines.append("# Token Usage & Cost Report\n")
    lines.append(f"- Generated: {meta['generated_at']}")
    lines.append(f"- Run audited: {meta['n_requests']} requests (`{meta['requests_path']}`), traces from `{meta['traces_path']}`")
    try:
        lines.append("- Agent backend(s) in traces: " + ", ".join(sorted({str((a.get('trace_meta') or {}).get('backend')) for a in audits})))
        lines.append("- Agent model(s) in traces: " + ", ".join(sorted({m for a in audits if (m := str((a.get('trace_meta') or {}).get('model') or '').strip())})))
    except Exception:
        pass
    lines.append(f"- Judge: backend={meta.get('judge_backend') or 'none'} model={meta.get('judge_model') or 'none'} mode={meta['judge_mode']}")
    lines.append("")
    lines.append("## Agent run (from traces)\n")
    lines.append("| Call type | Calls | Input tokens | Output tokens | Latency (s) | Est. cost (USD) |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for label, calls in [("Planner (incl. retries)", planner_calls), ("Creative inspection (LLM/VLM, non-cache)", inspector_calls)]:
        lines.append(
            f"| {label} | {len(calls)} | {_sum_tokens(calls, 'input_tokens')} | {_sum_tokens(calls, 'output_tokens')} | {_sum_latency(calls):.1f} | {_cost(calls):.4f} |"
        )
    total_in = _sum_tokens(agent_calls, "input_tokens")
    total_out = _sum_tokens(agent_calls, "output_tokens")
    lines.append(f"| **Total agent** | **{len(agent_calls)}** | **{total_in}** | **{total_out}** | **{_sum_latency(agent_calls):.1f}** | **{_cost(agent_calls):.4f}** |")
    lines.append("")
    lines.append(f"- Average tokens per request: {(total_in + total_out) / cases:.1f} (input {total_in / cases:.1f} + output {total_out / cases:.1f})")
    lines.append(f"- Estimated cost per request (USD): {_cost(agent_calls) / cases:.4f} at input ${price_in}/1M, output ${price_out}/1M tokens")
    lines.append(f"- Planner retries: {retries_total} extra attempts over {len(planner_calls)} planner calls (retry rate {retries_total / max(len(planner_calls),1):.1%} of planner calls were retries)")
    lines.append(f"- Creative inspection cache: {insp_hits} hits / {insp_attempts} triggered ad inspections in final traces ({(insp_hits / insp_attempts) if insp_attempts else 0:.1%} hit rate in this run; earlier development runs populated the cache)")
    lines.append("")
    lines.append("### Per-model breakdown (agent)\n")
    grouped = _by_model(agent_calls)
    if grouped:
        lines.append("| Model | Calls | Input | Output |")
        lines.append("| --- | --- | --- | --- |")
        for model, g in sorted(grouped.items()):
            lines.append(f"| {model} | {g['calls']} | {g['input']} | {g['output']} |")
    else:
        lines.append("No LLM calls recorded in traces.")
    lines.append("")
    lines.append("## Judge run (this evaluation)\n")
    if judge_calls:
        j_in = sum(int((j.get("usage") or {}).get("input_tokens") or 0) for j in judge_fresh)
        j_out = sum(int((j.get("usage") or {}).get("output_tokens") or 0) for j in judge_fresh)
        j_lat = sum(float(j.get("latency_s") or 0) for j in judge_fresh)
        lines.append(f"- Judged cases: {len(judge_calls)} (fresh calls {len(judge_fresh)}, cache hits {len(judge_calls) - len(judge_fresh)})")
        lines.append(f"- Judge tokens: input {j_in} + output {j_out} = {j_in + j_out} (fresh calls only)")
        lines.append(f"- Judge latency: {j_lat:.1f}s total (fresh calls)")
        lines.append(f"- Judge estimated cost (USD): {j_in / 1e6 * price_in + j_out / 1e6 * price_out:.4f} at the same assumed rates")
        jgroup = _by_model([{"model": j.get("model"), "usage": j.get("usage")} for j in judge_fresh])
        if jgroup:
            lines.append("")
            lines.append("| Judge model | Calls | Input | Output |")
            lines.append("| --- | --- | --- | --- |")
            for model, g in sorted(jgroup.items()):
                lines.append(f"| {model} | {g['calls']} | {g['input']} | {g['output']} |")
    else:
        lines.append("- No judge calls (judge mode off, or all judge calls failed — see evaluation report).")
    lines.append("")
    lines.append("## Cost assumptions & notes\n")
    lines.append(f"- Price assumptions: input ${price_in} per 1M tokens, output ${price_out} per 1M tokens (CLI flags `--price-input-per-million`/`--price-output-per-million`). With subscription-style CLI backends (no per-token billing), pass 0 and treat token counts as the cost driver.")
    lines.append("- Token counts are as reported by the backend in traces (`usage` fields); calls without reported usage contribute 0 to token sums but are counted in call totals. No API keys or credentials are included in this report.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit agent traces + CSV (evidence / reasoning / decision)")
    parser.add_argument("--requests", default=str(REPO_ROOT / "dataset" / "marketing_requests.csv"))
    parser.add_argument("--dataset-dir", default=str(REPO_ROOT / "dataset"),
                        help="directory containing SQLite stores, campaign_briefs/, and media/")
    parser.add_argument("--output", default=str(REPO_ROOT / "output.csv"))
    parser.add_argument("--traces-dir", default=str(CODE_DIR / "traces"))
    parser.add_argument("--evaluation-out", default=str(CODE_DIR / "evaluation" / "evaluation.md"))
    parser.add_argument("--usage-out", default=str(CODE_DIR / "evaluation" / "usage_report.md"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--judge-mode", choices=["all", "failures", "off"], default="all",
                        help="all: judge every case; failures: judge only deterministic warn/fail cases; off: no judge")
    parser.add_argument("--backend", default=None, help="judge backend: auto|http|opencode-cli|codex-cli")
    parser.add_argument("--judge-model", default=None)
    parser.add_argument("--price-input-per-million", type=float, default=0.0)
    parser.add_argument("--price-output-per-million", type=float, default=0.0)
    parser.add_argument("--judge-cache-dir", default=str(CODE_DIR / ".cache" / "judge"))
    args = parser.parse_args(argv)

    configure_dataset(dataset_dir=args.dataset_dir, requests_csv=args.requests)

    requests_path = Path(args.requests)
    output_path = Path(args.output)
    traces_dir = Path(args.traces_dir)
    with requests_path.open(newline="", encoding="utf-8") as fh:
        requests = list(csv.DictReader(fh))
    output_rows: dict[str, dict[str, str]] = {}
    if output_path.exists():
        with output_path.open(newline="", encoding="utf-8") as fh:
            output_rows = {r["case_id"]: r for r in csv.DictReader(fh)}

    judge_client: LLMClient | None = None
    judge_backend_label = None
    judge_model_label = None
    if args.judge_mode != "off":
        backend = args.backend or os.environ.get("LLM_BACKEND") or ("codex-cli" if _which("codex") else "auto")
        try:
            judge_client = LLMClient(backend=backend, model=args.judge_model)
            judge_backend_label = judge_client.backend
            judge_model_label = judge_client.model_for(False) or "codex-config-default"
            print(f"judge: backend={judge_backend_label} model={judge_model_label} mode={args.judge_mode}", flush=True)
        except LLMError as exc:
            print(f"judge unavailable ({exc}); continuing deterministic-only", flush=True)
            judge_client = None

    def _load_trace_plan(req: dict[str, str]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        cid = req["case_id"]
        trace_path = traces_dir / f"{cid}.json"
        trace = None
        if trace_path.exists():
            try:
                trace = json.loads(trace_path.read_text(encoding="utf-8"))
            except Exception:
                trace = None
        plan = None
        if cid in output_rows:
            try:
                plan = _parse_row(output_rows[cid])
            except Exception:
                plan = None
        return trace, plan

    def _audit_one(req: dict[str, str], use_judge: LLMClient | None) -> dict[str, Any]:
        trace, plan = _load_trace_plan(req)
        return audit_case(
            req["case_id"], req, plan, trace,
            judge_client=use_judge,
            judge_cache_dir=Path(args.judge_cache_dir) if use_judge else None,
        )

    def _run_batch(reqs: list[dict[str, str]], use_judge: LLMClient | None) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if args.workers > 1 and len(reqs) > 1:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {pool.submit(_audit_one, r, use_judge): r["case_id"] for r in reqs}
                for fut in as_completed(futures):
                    cid = futures[fut]
                    out[cid] = fut.result()
        else:
            for r in reqs:
                out[r["case_id"]] = _audit_one(r, use_judge)
        return out

    started = time.time()
    if args.judge_mode == "failures" and judge_client is not None:
        # First run full deterministic checks (Dim 1, Dim 3, deterministic Dim 2);
        # then run the LLM judge only on cases with any deterministic warn/fail.
        audits_by_case = _run_batch(requests, None)
        needs_judge = [
            req for req in requests
            if audits_by_case[req["case_id"]]["overall"] != PASS
        ]
        if needs_judge:
            audits_by_case.update(_run_batch(needs_judge, judge_client))
    else:
        audits_by_case = _run_batch(requests, judge_client if args.judge_mode != "off" else None)

    audits = [audits_by_case[r["case_id"]] for r in requests]
    for a in audits:
        print(f"{a['case_id']}: overall={a['overall']} ev={a['evidence_status']} re={a['reasoning_status']} de={a['decision_status']}", flush=True)

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "requests_path": str(requests_path),
        "output_path": str(output_path),
        "traces_path": str(traces_dir),
        "n_requests": len(requests),
        "judge_mode": args.judge_mode if judge_client else "off(unavailable)",
        "judge_backend": judge_backend_label,
        "judge_model": judge_model_label,
        "price_input_per_million": args.price_input_per_million,
        "price_output_per_million": args.price_output_per_million,
    }
    eval_text = render_evaluation(audits, meta)
    usage_text = render_usage(audits, meta)
    eval_out = Path(args.evaluation_out)
    usage_out = Path(args.usage_out)
    eval_out.parent.mkdir(parents=True, exist_ok=True)
    eval_out.write_text(eval_text, encoding="utf-8")
    usage_out.write_text(usage_text, encoding="utf-8")

    counts = _status_counts(audits, "overall") if False else None
    overall: dict[str, int] = {PASS: 0, WARN: 0, FAIL: 0}
    for a in audits:
        overall[a["overall"]] = overall.get(a["overall"], 0) + 1
    print(
        f"done in {time.time() - started:.1f}s: overall pass={overall.get(PASS,0)} warn={overall.get(WARN,0)} "
        f"fail={overall.get(FAIL,0)} of {len(audits)} -> {eval_out}, {usage_out}",
        flush=True,
    )
    return 0


def _which(name: str) -> str | None:
    import shutil

    return shutil.which(name)


if __name__ == "__main__":
    raise SystemExit(main())
