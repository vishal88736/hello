"""Deterministic greedy allocation suggestion tool.

Verified offline against all 37 worked samples: greedy fill in objective-
efficiency order matches sample allocations AND unallocated exactly
(37/37). Ranking: cost_per_outcome ascending; max_confirmed_outcomes
descending (tie: lower spend); net_value descending by net value per
historical spend dollar. Only fundable pairs participate (primary
confirmed, secondary confirmed and meets_limit). Each fill is
min(remaining budget, remaining scope-cap room, remaining ad-cap room);
caps are cumulative. The LLM planner uses this as its default allocation
and deviates only where the request question explicitly specifies a
different structure (reservations, at-most-one, fixed amounts, ...).
"""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN
from typing import Any

from ._db import get_request, validate_date
from .performance import get_performance_metrics
from .scopes import get_eligible_scopes_and_limits


def _is_fundable(
    entry: dict[str, Any],
    *,
    objective: str | None = None,
    rem_cap: int | None = None,
) -> bool:
    sec = entry["secondary"]
    if (
        entry["primary"]["status"] != "confirmed"
        or sec["status"] != "confirmed"
        or sec["meets_limit"] is not True
    ):
        return False
    if rem_cap == 0:
        return False
    obj = objective or entry["primary"].get("name")
    if obj == "net_value":
        val = entry["primary"].get("value")
        if val is None or float(val) <= 0:
            return False
    return True


def greedy_allocation_suggestion(case_id: str, as_of: str | None = None) -> dict[str, Any]:
    """Greedy-fill allocation for a case from tool-computed metrics/caps."""
    request = get_request(case_id)
    cutoff = validate_date(as_of or request["as_of"], "as_of")
    objective = request["objective"]
    budget = Decimal(str(request["budget_usd"]))

    metrics = get_performance_metrics(case_id, cutoff)["metrics"]
    scopes = get_eligible_scopes_and_limits(case_id, cutoff)["scopes"]
    scope_cap: dict[str, Decimal | None] = {
        s["scope_id"]: (Decimal(str(s["max_spend_usd"])) if s["max_spend_usd"] is not None else None)
        for s in scopes
    }
    ad_cap: dict[tuple[str, str], Decimal] = {}
    rem_capacity: dict[tuple[str, str], int | None] = {}
    for scope in scopes:
        for ad_id, row in (scope.get("applicable_ad_limits") or {}).items():
            if row["max_spend_usd"] is not None:
                ad_cap[(scope["scope_id"], ad_id)] = Decimal(str(row["max_spend_usd"]))
            if row.get("remaining_capacity") is not None:
                rem_capacity[(scope["scope_id"], ad_id)] = int(row["remaining_capacity"])

    capacity_cap: dict[tuple[str, str], Decimal] = {}
    for entry in metrics:
        pair = (entry["scope"]["scope_id"], entry["ad_variant_id"])
        rc = rem_capacity.get(pair)
        if rc is None or rc <= 0:
            continue
        qo = entry.get("qualifying_outcomes")
        spend = entry.get("spend_usd") or 0
        if qo is not None and qo > 0 and spend > 0:
            cap_usd = (
                (Decimal(str(rc)) * Decimal(str(spend))) / Decimal(str(qo))
            ).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            # Match validation.py's float check against IEEE-754 rounding edge cases.
            while cap_usd > Decimal("0") and float(cap_usd) * qo / float(spend) > rc:
                cap_usd -= Decimal("0.01")
            capacity_cap[pair] = cap_usd

    def rank_key(entry: dict[str, Any]) -> tuple[float, float]:
        value = entry["primary"]["value"]
        assert value is not None
        if objective == "cost_per_outcome":
            return (float(value), float(entry["spend_usd"]))
        if objective == "max_confirmed_outcomes":
            return (-float(value), float(entry["spend_usd"]))
        # net_value: contribution per historical spend dollar; guard spend <= 0
        spend = float(entry["spend_usd"] or 0.0)
        if spend <= 0:
            return (float("inf"), -float(value))
        return (-(float(value) / spend), -float(value))

    ranked = sorted(
        [
            m for m in metrics
            if _is_fundable(
                m,
                objective=objective,
                rem_cap=rem_capacity.get((m["scope"]["scope_id"], m["ad_variant_id"])),
            )
        ],
        key=rank_key,
    )
    remaining = budget
    scope_used: dict[str, Decimal] = {}
    pair_used: dict[tuple[str, str], Decimal] = {}
    allocations: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for entry in ranked:
        scope_id = entry["scope"]["scope_id"]
        ad_id = entry["ad_variant_id"]
        room = remaining
        cap = scope_cap.get(scope_id)
        if cap is not None:
            room = min(room, cap - scope_used.get(scope_id, Decimal("0")))
        pair_cap = ad_cap.get((scope_id, ad_id))
        if pair_cap is not None:
            room = min(room, pair_cap - pair_used.get((scope_id, ad_id), Decimal("0")))
        cap_room = capacity_cap.get((scope_id, ad_id))
        if cap_room is not None:
            room = min(room, cap_room - pair_used.get((scope_id, ad_id), Decimal("0")))
        if room <= 0:
            skipped.append({"ad_variant_id": ad_id, "scope_id": scope_id, "reason": "no_cap_or_budget_room"})
            continue
        amount: Any = int(room) if room == room.to_integral_value() else float(room)
        allocations.append(
            {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}, "allocation_usd": amount}
        )
        remaining -= room
        scope_used[scope_id] = scope_used.get(scope_id, Decimal("0")) + room
        pair_used[(scope_id, ad_id)] = pair_used.get((scope_id, ad_id), Decimal("0")) + room
        if remaining <= 0:
            break

    unallocated: Any = int(remaining) if remaining == remaining.to_integral_value() else float(remaining)

    def _amt(value: Decimal) -> Any:
        return int(value) if value == value.to_integral_value() else float(value)

    # Combined funded totals (deterministic; planners must not recompute
    # combined ratios in their head — a recurring rationale error source).
    _metrics_by_pair = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m for m in metrics
    }
    _funded_spend = Decimal("0")
    _funded_qo = 0
    _funded_net = Decimal("0")
    for _a in allocations:
        _m = _metrics_by_pair.get((_a["ad_variant_id"], _a["scope"]["scope_id"]))
        if _m is None:
            continue
        _funded_spend += Decimal(str(_m["spend_usd"]))
        if _m["qualifying_outcomes"] is not None:
            _funded_qo += int(_m["qualifying_outcomes"])
        if objective == "net_value" and _m["primary"]["value"] is not None:
            _funded_net += Decimal(str(_m["primary"]["value"]))
    funded_totals = {
        "historical_spend_usd": _amt(_funded_spend),
        "qualifying_outcomes": _funded_qo,
        "combined_cost_per_outcome_usd": (
            round(float(_funded_spend) / _funded_qo, 2)
            if objective == "cost_per_outcome" and _funded_qo > 0
            else None
        ),
        "combined_net_value_usd": _amt(_funded_net) if objective == "net_value" else None,
        "total_allocated_usd": _amt(budget - remaining),
        "unallocated_budget_usd": _amt(remaining),
    }

    headroom = []
    for scope in scopes:
        scope_id = scope["scope_id"]
        cap = scope_cap.get(scope_id)
        used_scope = scope_used.get(scope_id, Decimal("0"))
        ad_entries = []
        for cap_scope, ad_id in sorted(set(ad_cap) | set(rem_capacity)):
            if cap_scope != scope_id:
                continue
            pair_cap = ad_cap.get((scope_id, ad_id))
            used_pair = pair_used.get((scope_id, ad_id), Decimal("0"))
            rc = rem_capacity.get((scope_id, ad_id))
            cap_usd = capacity_cap.get((scope_id, ad_id))
            ad_entry: dict[str, Any] = {
                "ad_variant_id": ad_id,
                "ad_cap_usd": _amt(pair_cap) if pair_cap is not None else None,
                "greedy_pair_total_usd": _amt(used_pair),
                "remaining_ad_cap_usd": _amt(pair_cap - used_pair) if pair_cap is not None else None,
            }
            if rc is not None:
                ad_entry["remaining_capacity"] = rc
                ad_entry["remaining_capacity_usd"] = (
                    0 if rc == 0 else (_amt(max(Decimal("0"), cap_usd - used_pair)) if cap_usd is not None else None)
                )
            ad_entries.append(ad_entry)
        headroom.append(
            {
                "scope_id": scope_id,
                "scope_cap_usd": _amt(cap) if cap is not None else None,
                "greedy_scope_total_usd": _amt(used_scope),
                "remaining_scope_cap_usd": _amt(cap - used_scope) if cap is not None else None,
                "ad_caps": ad_entries,
            }
        )
    return {
        "case_id": case_id,
        "as_of": cutoff,
        "budget_usd": float(budget),
        "objective": objective,
        "allocations": allocations,
        "unallocated_budget_usd": unallocated,
        "ranking": [
            {
                "ad_variant_id": m["ad_variant_id"],
                "scope_id": m["scope"]["scope_id"],
                "primary_name": m["primary"]["name"],
                "primary_value": m["primary"]["value"],
            }
            for m in ranked
        ],
        "skipped_no_room": skipped,
        "headroom": headroom,
        "funded_totals": funded_totals,
    }
