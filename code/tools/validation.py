"""Tool 6: hard plan validator.

validate_plan() never trusts the plan's own arithmetic: budget, caps, and
guardrail status are recomputed with the deterministic tools above and the
plan is rejected on any mismatch. Rules enforced (SPEC.md §2-3, verified on
all 37 worked samples, which this validator accepts):

- exact JSON schema per output column (closed key sets; comparisons allow
  extra feasibility keys as warnings only, per output_json.md guidance);
- sum(allocations) + unallocated == request budget, exact (Decimal);
- every allocated scope belongs to the case and has eligible = 1;
- per-scope allocation totals <= case_scopes.max_spend_usd;
- per-(scope, ad) totals <= latest applicable ad_limits.max_spend_usd
  (effective_on and reported_on both <= as_of), and remaining_capacity
  (0 blocks; >0 bounds projected outcomes at the historical rate);
- allocated ad exists, is a campaign ad of the request's campaign;
- allocated pair has a computed metrics entry with primary status confirmed
  and secondary status confirmed with meets_limit True — funding a
  confirmed-failing or unclosed/pending guardrail is an error unless the
  caller explicitly passes allow_pending_guardrail=True (confirmed failures
  stay errors even then);
- decision_metrics entries present in the plan must match computed values
  (status and numeric value) for confirmed metrics.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from ._db import fetchall, get_request, scopes_for_case
from .performance import get_performance_metrics
from .scopes import get_applicable_ad_limit

ALLOWED_STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
_TOP_KEYS = {
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
}
_JSON_FIELDS = [
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _parse_plan(plan_json: Any, errors: list[str]) -> dict[str, Any] | None:
    if isinstance(plan_json, str):
        try:
            plan_json = json.loads(plan_json)
        except json.JSONDecodeError as exc:
            errors.append(f"SCHEMA: plan_json string is not valid JSON ({exc})")
            return None
    if not isinstance(plan_json, dict):
        errors.append("SCHEMA: plan must be a JSON object / dict")
        return None
    plan = dict(plan_json)
    for field in _JSON_FIELDS:
        value = plan.get(field)
        if isinstance(value, str):
            try:
                plan[field] = json.loads(value) if value.strip() else None
            except json.JSONDecodeError as exc:
                errors.append(f"SCHEMA: {field} is not valid JSON ({exc})")
    return plan


def _check_scope_obj(obj: Any, where: str, errors: list[str]) -> str | None:
    if not isinstance(obj, dict) or set(obj) != {"scope_id"} or not isinstance(obj.get("scope_id"), str):
        errors.append(f"SCHEMA: {where}.scope must be exactly {{'scope_id': str}}")
        return None
    return obj["scope_id"]


def validate_plan(
    case_id: str,
    plan_json: Any,
    *,
    allow_pending_guardrail: bool = False,
) -> dict[str, Any]:
    """Hard-validate one plan (dict, or JSON string; *_json cells may be
    lists or JSON strings). Returns {case_id, valid, errors, warnings, checks}.
    Malformed plans return valid=False with errors instead of raising; an
    unknown case_id likewise returns a structured failure.
    """
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}

    try:
        request = get_request(case_id)
    except KeyError:
        return {
            "case_id": case_id,
            "valid": False,
            "errors": [f"UNKNOWN_CASE: no request for case_id {case_id!r}"],
            "warnings": [],
            "checks": {},
        }
    as_of = request["as_of"]
    budget = _dec(request["budget_usd"])

    plan = _parse_plan(plan_json, errors)
    if plan is None:
        return {"case_id": case_id, "valid": False, "errors": errors, "warnings": warnings, "checks": checks}

    # ---- top-level schema -------------------------------------------------
    unknown_top = set(plan) - _TOP_KEYS
    if unknown_top:
        errors.append(f"SCHEMA: unknown top-level keys {sorted(unknown_top)}")
    for key in sorted(_TOP_KEYS - {"case_id"}):
        if key not in plan:
            errors.append(f"SCHEMA: missing required key {key}")
    if "case_id" in plan and plan["case_id"] != case_id:
        errors.append(f"SCHEMA: plan case_id {plan['case_id']!r} != {case_id!r}")

    parsed: dict[str, Any] = {}
    for field in _JSON_FIELDS:
        value = plan.get(field)
        if value is None:
            if field in plan:
                errors.append(f"SCHEMA: {field} must be a JSON array")
            parsed[field] = []
            continue
        if not isinstance(value, list):
            errors.append(f"SCHEMA: {field} must be a JSON array of objects")
            parsed[field] = []
            continue
        parsed[field] = value

    allocations = parsed["allocations_json"]
    decision_metrics = parsed["decision_metrics_json"]
    creatives = parsed["creative_recommendations_json"]
    comparisons = parsed["comparisons_json"]
    evidence = parsed["evidence_refs_json"]

    # ---- allocations schema ----------------------------------------------
    alloc_rows: list[tuple[str, str, Any]] = []  # (ad_id, scope_id, amount)
    for i, entry in enumerate(allocations):
        where = f"allocations_json[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"SCHEMA: {where} must be an object")
            continue
        if set(entry) != {"ad_variant_id", "scope", "allocation_usd"}:
            errors.append(
                f"SCHEMA: {where} keys must be exactly ad_variant_id/scope/allocation_usd, got {sorted(entry)}"
            )
            continue
        if not isinstance(entry["ad_variant_id"], str):
            errors.append(f"SCHEMA: {where}.ad_variant_id must be a string")
            continue
        scope_id = _check_scope_obj(entry.get("scope"), where, errors)
        amount = entry["allocation_usd"]
        if not _is_number(amount) or _dec(amount) <= 0:
            errors.append(f"SCHEMA: {where}.allocation_usd must be a positive number")
            continue
        if scope_id:
            alloc_rows.append((entry["ad_variant_id"], scope_id, amount))

    unallocated = plan.get("unallocated_budget_usd")
    if not _is_number(unallocated) or _dec(unallocated) < 0:
        errors.append("SCHEMA: unallocated_budget_usd must be a non-negative number")
        unallocated = 0

    # ---- budget reconciliation (exact, Decimal) ---------------------------
    alloc_total = sum((_dec(a) for _, _, a in alloc_rows), Decimal("0"))
    checks["allocation_total_usd"] = float(alloc_total)
    checks["unallocated_budget_usd"] = float(_dec(unallocated)) if _is_number(unallocated) else None
    checks["request_budget_usd"] = float(budget)
    if _is_number(unallocated) and alloc_total + _dec(unallocated) != budget:
        errors.append(
            f"BUDGET_MISMATCH: allocations {alloc_total} + unallocated {_dec(unallocated)} "
            f"!= request budget {budget}"
        )

    # ---- decision_metrics schema ------------------------------------------
    for i, entry in enumerate(decision_metrics):
        where = f"decision_metrics_json[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"SCHEMA: {where} must be an object")
            continue
        allowed = {"ad_variant_id", "scope", "primary", "secondary", "spend_usd", "qualifying_outcomes"}
        if not allowed.issuperset(entry) or not {"ad_variant_id", "scope", "primary", "secondary"} <= set(entry):
            errors.append(f"SCHEMA: {where} keys {sorted(entry)} outside allowed/required set")
            continue
        _check_scope_obj(entry.get("scope"), where, errors)
        for part in ("primary", "secondary"):
            obj = entry.get(part)
            if not isinstance(obj, dict):
                errors.append(f"SCHEMA: {where}.{part} must be an object")
                continue
            required = {"name", "value", "unit", "status"}
            extra_allowed = {"operator", "limit", "meets_limit", "numerator", "denominator"} if part == "secondary" else set()
            if not required <= set(obj) or not set(obj) <= required | extra_allowed:
                errors.append(f"SCHEMA: {where}.{part} keys {sorted(obj)} invalid")
                continue
            if obj.get("status") not in ALLOWED_STATUSES:
                errors.append(f"SCHEMA: {where}.{part}.status {obj.get('status')!r} not in {sorted(ALLOWED_STATUSES)}")
            if obj.get("value") is not None and not _is_number(obj["value"]):
                errors.append(f"SCHEMA: {where}.{part}.value must be numeric or null")
            if obj.get("status") == "confirmed" and obj.get("value") is None:
                errors.append(f"SCHEMA: {where}.{part} is confirmed but value is null")
        sec = entry.get("secondary") if isinstance(entry.get("secondary"), dict) else {}
        if sec:
            if not {"operator", "limit", "meets_limit"} <= set(sec):
                errors.append(f"SCHEMA: {where}.secondary must carry operator/limit/meets_limit")
            if sec.get("value") is None and sec.get("meets_limit") is not None:
                errors.append(f"SCHEMA: {where}.secondary value is null but meets_limit is not null")
            if sec.get("meets_limit") is not None and not isinstance(sec["meets_limit"], bool):
                errors.append(f"SCHEMA: {where}.secondary.meets_limit must be bool or null")
        if "spend_usd" in entry and not _is_number(entry["spend_usd"]):
            errors.append(f"SCHEMA: {where}.spend_usd must be numeric")
        if "qualifying_outcomes" in entry and (
            not isinstance(entry["qualifying_outcomes"], int) or isinstance(entry["qualifying_outcomes"], bool)
        ):
            errors.append(f"SCHEMA: {where}.qualifying_outcomes must be an integer")

    # ---- creative recommendations schema -----------------------------------
    for i, entry in enumerate(creatives):
        where = f"creative_recommendations_json[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"SCHEMA: {where} must be an object")
            continue
        allowed = {"ad_variant_id", "element", "proposed_change", "reference", "reason", "source_id"}
        if not {"ad_variant_id", "element", "proposed_change"} <= set(entry) or not allowed.issuperset(entry):
            errors.append(f"SCHEMA: {where} keys {sorted(entry)} outside allowed/required set")
            continue
        if entry["ad_variant_id"] is not None and not isinstance(entry["ad_variant_id"], str):
            errors.append(f"SCHEMA: {where}.ad_variant_id must be a string or null")
        for key in ("element", "proposed_change"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                errors.append(f"SCHEMA: {where}.{key} must be a non-empty string")

    # ---- comparisons schema -------------------------------------------------
    comp_allowed = {
        "status", "comparison_id", "arms", "varied", "held_fixed", "finding",
        "decision_rule", "estimated_cost_usd", "available_for_test_usd",
        "fits_budget", "fits_deadline",
    }
    for i, entry in enumerate(comparisons):
        where = f"comparisons_json[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"SCHEMA: {where} must be an object")
            continue
        extra = set(entry) - comp_allowed
        if extra:
            warnings.append(f"SCHEMA: {where} has non-standard keys {sorted(extra)} (allowed as feasibility fields)")
        if not {"status", "comparison_id", "arms", "varied", "held_fixed"} <= set(entry):
            errors.append(f"SCHEMA: {where} missing required comparison keys")
            continue
        status = entry["status"]
        if status not in ("analyzed", "proposed"):
            errors.append(f"SCHEMA: {where}.status must be analyzed|proposed")
        if status == "analyzed":
            if not isinstance(entry["comparison_id"], str):
                errors.append(f"SCHEMA: {where} analyzed comparison_id must be a string")
            if not isinstance(entry.get("finding"), str) or not entry["finding"].strip():
                errors.append(f"SCHEMA: {where} analyzed entry needs a finding")
        if status == "proposed":
            if entry["comparison_id"] is not None:
                errors.append(f"SCHEMA: {where} proposed comparison_id must be null")
            if not isinstance(entry.get("decision_rule"), str) or not entry["decision_rule"].strip():
                errors.append(f"SCHEMA: {where} proposed entry needs a decision_rule")
        for key in ("arms", "varied", "held_fixed"):
            if not isinstance(entry[key], list) or not all(isinstance(x, str) for x in entry[key]):
                errors.append(f"SCHEMA: {where}.{key} must be a list of strings")
        if "arms" in entry and isinstance(entry["arms"], list) and len(entry["arms"]) < 2:
            errors.append(f"SCHEMA: {where}.arms must list at least 2 arms")
        for key in ("estimated_cost_usd", "available_for_test_usd"):
            if key in entry and not _is_number(entry[key]):
                errors.append(f"SCHEMA: {where}.{key} must be numeric")
        for key in ("fits_budget", "fits_deadline"):
            if key in entry and not isinstance(entry[key], bool):
                errors.append(f"SCHEMA: {where}.{key} must be bool")

    # Proposed creative-varying test without its creative edit entry: in all
    # 7 sample cases with comparisons, creative_recommendations is populated
    # in exactly the same cases; a proposed test that varies copy/a creative
    # element must describe that edit in creative_recommendations_json.
    _CREATIVE_VARIED_RE = re.compile(
        r"\b(copy|sentence|message|wording|headline|opening|image|video|visual|creative|framing|scene|shot|cup)\b",
        re.IGNORECASE,
    )
    proposed_creative_tests = [
        entry
        for entry in comparisons
        if isinstance(entry, dict)
        and entry.get("status") == "proposed"
        and any(
            _CREATIVE_VARIED_RE.search(str(v))
            for v in (entry.get("varied") or [])
            if isinstance(v, str)
        )
    ]
    if proposed_creative_tests and not creatives:
        errors.append(
            "CREATIVE_MISSING_FOR_PROPOSED_TEST: a proposed comparison varies a creative element "
            "but creative_recommendations_json is empty"
        )

    # ---- evidence schema -----------------------------------------------------
    # Existence grounding: every cited source_id must be tied to this case's
    # scopes/deliveries/reports/limits/comparisons, OR be a catalog ad /
    # peer-benchmark delivery/scope (peer scopes carry case_id IS NULL in
    # case_scopes.sqlite, e.g. ground-truth case_33 citing peer delivery_736
    # in scope_273). Client deliveries/limits/comparisons from *other* cases
    # are rejected as misattributed citations.
    from tools._db import fetchall as _fetchall

    _case_scopes = scopes_for_case(case_id)
    _scope_ids = [s["scope_id"] for s in _case_scopes]
    _allowed_sources: set[str] = {case_id, request["campaign_id"]}
    _allowed_sources.update(_scope_ids)
    _delivery_ids: list[str] = []
    if _scope_ids:
        _sph = ",".join("?" * len(_scope_ids))
        for _row in _fetchall(
            "delivery_report.sqlite",
            f"SELECT delivery_id, ad_id FROM delivery_report WHERE scope_id IN ({_sph})",
            tuple(_scope_ids),
        ):
            _delivery_ids.append(_row["delivery_id"])
            _allowed_sources.add(_row["delivery_id"])
            _allowed_sources.add(_row["ad_id"])
        for _row in _fetchall(
            "ad_limits.sqlite",
            f"SELECT limit_id FROM ad_limits WHERE scope_id IN ({_sph})",
            tuple(_scope_ids),
        ):
            _allowed_sources.add(_row["limit_id"])
    # Peer benchmark scopes (case_id IS NULL) and their deliveries/segments, plus
    # catalog ads, remain globally citable as creative/benchmark references.
    _peer_scope_ids = [
        _row["scope_id"]
        for _row in _fetchall("case_scopes.sqlite", "SELECT scope_id FROM case_scopes WHERE case_id IS NULL")
    ]
    _allowed_sources.update(_peer_scope_ids)
    _segment_delivery_ids = list(_delivery_ids)
    if _peer_scope_ids:
        _pph = ",".join("?" * len(_peer_scope_ids))
        for _row in _fetchall(
            "delivery_report.sqlite",
            f"SELECT delivery_id, ad_id FROM delivery_report WHERE scope_id IN ({_pph})",
            tuple(_peer_scope_ids),
        ):
            _allowed_sources.add(_row["delivery_id"])
            _allowed_sources.add(_row["ad_id"])
            _segment_delivery_ids.append(_row["delivery_id"])
    if _delivery_ids:
        _ph = ",".join("?" * len(_delivery_ids))
        # Report IDs and comparison IDs are strictly case-tied.
        for _table in ("outcome_reports", "secondary_reports"):
            for _row in _fetchall(
                f"{_table}.sqlite",
                f"SELECT report_id FROM {_table} WHERE delivery_id IN ({_ph})",
                tuple(_delivery_ids),
            ):
                _allowed_sources.add(_row["report_id"])
        for _row in _fetchall(
            "ab_tests.sqlite",
            f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({_ph})",
            tuple(_delivery_ids),
        ):
            _allowed_sources.add(_row["comparison_id"])
    if _segment_delivery_ids:
        _sgph = ",".join("?" * len(_segment_delivery_ids))
        for _row in _fetchall(
            "video_segment_metrics.sqlite",
            f"SELECT segment_report_id FROM video_segment_metrics WHERE delivery_id IN ({_sgph})",
            tuple(_segment_delivery_ids),
        ):
            _allowed_sources.add(_row["segment_report_id"])
    for _row in _fetchall("ads.sqlite", "SELECT ad_id FROM ads"):
        _allowed_sources.add(_row["ad_id"])

    for i, entry in enumerate(evidence):
        where = f"evidence_refs_json[{i}]"
        if not isinstance(entry, dict) or set(entry) != {"source_id", "detail"}:
            errors.append(f"SCHEMA: {where} keys must be exactly source_id/detail")
            continue
        if not isinstance(entry["source_id"], str) or not entry["source_id"].strip():
            errors.append(f"SCHEMA: {where}.source_id must be a non-empty string")
            continue
        if not isinstance(entry["detail"], str) or not entry["detail"].strip():
            errors.append(f"SCHEMA: {where}.detail must be a non-empty string")
        if entry["source_id"] not in _allowed_sources:
            errors.append(
                f"EVIDENCE_UNKNOWN_SOURCE: {where}.source_id {entry['source_id']!r} "
                "is not a record tied to this case (use only source_ids from the evidence packet)"
            )

    rationale = plan.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        errors.append("SCHEMA: rationale must be a non-empty string")

    # ---- eligibility, caps, ads ---------------------------------------------
    scopes_by_id = {s["scope_id"]: s for s in scopes_for_case(case_id)}
    ads_by_id = {a["ad_id"]: a for a in fetchall("ads.sqlite", "SELECT * FROM ads")}

    per_scope: dict[str, Decimal] = {}
    per_pair: dict[tuple[str, str], Decimal] = {}
    for ad_id, scope_id, amount in alloc_rows:
        per_scope[scope_id] = per_scope.get(scope_id, Decimal("0")) + _dec(amount)
        per_pair[(scope_id, ad_id)] = per_pair.get((scope_id, ad_id), Decimal("0")) + _dec(amount)

    for (scope_id, ad_id), total in sorted(per_pair.items()):
        scope = scopes_by_id.get(scope_id)
        if scope is None:
            errors.append(f"ELIGIBILITY: scope {scope_id} does not belong to case {case_id}")
            continue
        if scope["eligible"] != 1:
            errors.append(
                f"ELIGIBILITY: scope {scope_id} eligible={scope['eligible']!r} (only eligible=1 may be funded)"
            )
        ad = ads_by_id.get(ad_id)
        if ad is None:
            errors.append(f"AD_UNKNOWN: ad {ad_id} not in ads.sqlite")
        else:
            if ad["ad_source"] != "campaign":
                errors.append(f"AD_SOURCE: ad {ad_id} ad_source={ad['ad_source']!r}; peer ads are benchmarks, not fundable")
            if ad["campaign_id"] != request["campaign_id"]:
                errors.append(
                    f"AD_CAMPAIGN: ad {ad_id} belongs to {ad['campaign_id']}, not request campaign {request['campaign_id']}"
                )
        limit_row = get_applicable_ad_limit(scope_id, ad_id, as_of)
        if limit_row is not None and limit_row["max_spend_usd"] is not None:
            if total > _dec(limit_row["max_spend_usd"]):
                errors.append(
                    f"AD_CAP: ({scope_id}, {ad_id}) allocated {total} exceeds "
                    f"applicable {limit_row['limit_id']} max_spend_usd {limit_row['max_spend_usd']} at {as_of}"
                )
            if limit_row["remaining_capacity"] == 0:
                errors.append(
                    f"AD_CAPACITY: ({scope_id}, {ad_id}) remaining_capacity=0 under {limit_row['limit_id']}"
                )

    for scope_id, total in sorted(per_scope.items()):
        scope = scopes_by_id.get(scope_id)
        if scope is not None and scope["max_spend_usd"] is not None and total > _dec(scope["max_spend_usd"]):
            errors.append(
                f"SCOPE_CAP: scope {scope_id} allocated {total} exceeds max_spend_usd {scope['max_spend_usd']}"
            )
    checks["scope_totals_usd"] = {k: float(v) for k, v in sorted(per_scope.items())}
    checks["pair_totals_usd"] = {f"{k[0]}|{k[1]}": float(v) for k, v in sorted(per_pair.items())}

    # ---- computed metrics: guardrail + plan/metric cross-check --------------
    computed = get_performance_metrics(case_id, as_of)
    by_pair: dict[tuple[str, str], dict[str, Any]] = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m for m in computed["metrics"]
    }
    checks["computed_metric_entries"] = len(by_pair)

    for (scope_id, ad_id), total in sorted(per_pair.items()):
        entry = by_pair.get((ad_id, scope_id))
        if entry is None:
            errors.append(
                f"NO_EVIDENCE: allocated ({ad_id}, {scope_id}) has no delivered metrics entry in an eligible scope by {as_of}"
            )
            continue
        if entry["primary"]["status"] != "confirmed":
            errors.append(
                f"PRIMARY_NOT_CONFIRMED: ({ad_id}, {scope_id}) primary status "
                f"{entry['primary']['status']!r} at {as_of}; cannot support funding"
            )
        sec = entry["secondary"]
        if sec["status"] == "confirmed" and sec["meets_limit"] is not True:
            errors.append(
                f"GUARDRAIL_FAIL: ({ad_id}, {scope_id}) {sec['name']}={sec['value']} "
                f"violates {sec['operator']} {sec['limit']}"
            )
        elif sec["status"] != "confirmed":
            if not allow_pending_guardrail:
                errors.append(
                    f"GUARDRAIL_PENDING: ({ad_id}, {scope_id}) secondary status "
                    f"{sec['status']!r} (unclosed at {as_of}); funding unclosed guardrails is disallowed"
                )
            else:
                warnings.append(
                    f"GUARDRAIL_PENDING: ({ad_id}, {scope_id}) funded with {sec['status']} guardrail (explicitly allowed by caller)"
                )
        # remaining_capacity > 0: projected outcomes at the historical rate
        limit_row = get_applicable_ad_limit(scope_id, ad_id, as_of)
        remcap = limit_row["remaining_capacity"] if limit_row else None
        if remcap and entry["primary"]["status"] == "confirmed" and entry["spend_usd"] > 0:
            hist_qo = entry["qualifying_outcomes"]
            if hist_qo is not None:
                projected = float(total) * hist_qo / float(entry["spend_usd"])
                checks.setdefault("remaining_capacity_checks", []).append(
                    {"scope_id": scope_id, "ad_variant_id": ad_id,
                     "projected_outcomes": projected, "remaining_capacity": remcap}
                )
                if projected > remcap:
                    errors.append(
                        f"AD_CAPACITY: ({scope_id}, {ad_id}) projected {projected:.2f} outcomes "
                        f"exceeds remaining_capacity {remcap} under {limit_row['limit_id']}"
                    )

    for i, entry in enumerate(decision_metrics):
        if not isinstance(entry, dict) or not isinstance(entry.get("scope"), dict):
            continue
        pair = (entry.get("ad_variant_id"), entry["scope"].get("scope_id"))
        computed_entry = by_pair.get(pair)  # type: ignore[arg-type]
        if computed_entry is None:
            errors.append(
                f"METRIC_MISMATCH: decision_metrics_json[{i}] pair {pair} has no computed entry "
                f"(eligible-scope delivery by {as_of})"
            )
            continue
        for part in ("primary", "secondary"):
            plan_part = entry.get(part) or {}
            comp_part = computed_entry[part]
            if plan_part.get("name") != comp_part["name"]:
                errors.append(f"METRIC_MISMATCH: [{i}].{part}.name {plan_part.get('name')!r} != computed {comp_part['name']!r}")
            if plan_part.get("unit") != comp_part["unit"]:
                errors.append(f"METRIC_MISMATCH: [{i}].{part}.unit {plan_part.get('unit')!r} != computed {comp_part['unit']!r}")
            if plan_part.get("status") != comp_part["status"]:
                if plan_part.get("status") == "projected":
                    warnings.append(f"METRIC_MISMATCH: [{i}].{part} plan status 'projected' vs computed '{comp_part['status']}' (forecast entry, value not cross-checked)")
                    continue
                errors.append(f"METRIC_MISMATCH: [{i}].{part}.status {plan_part.get('status')!r} != computed {comp_part['status']!r}")
                continue
            if comp_part["status"] == "confirmed":
                if not _is_number(plan_part.get("value")) or float(plan_part["value"]) != float(comp_part["value"]):
                    errors.append(
                        f"METRIC_MISMATCH: [{i}].{part}.value {plan_part.get('value')!r} != computed {comp_part['value']!r}"
                    )
        if "spend_usd" in entry and float(entry["spend_usd"]) != float(computed_entry["spend_usd"]):
            errors.append(f"METRIC_MISMATCH: [{i}].spend_usd {entry['spend_usd']!r} != computed {computed_entry['spend_usd']!r}")
        if "qualifying_outcomes" in entry and entry["qualifying_outcomes"] != computed_entry["qualifying_outcomes"]:
            errors.append(
                f"METRIC_MISMATCH: [{i}].qualifying_outcomes {entry['qualifying_outcomes']!r} != computed {computed_entry['qualifying_outcomes']!r}"
            )

    return {
        "case_id": case_id,
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }
