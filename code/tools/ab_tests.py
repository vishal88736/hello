"""Tool 4: completed A/B comparisons for a case, within ``as_of``.

Association: a comparison belongs to a case when its arm deliveries ran in
one of the case's scopes. Strict cutoff: only arms whose delivery_date and
whose ab_tests.reported_on are on/before as_of are included; excluded arms
are listed so an incomplete comparison can never masquerade as complete.
"""

from __future__ import annotations

import re
from typing import Any

from ._db import (
    deliveries_for_scope,
    fetchall,
    get_request,
    scopes_for_case,
    validate_date,
)

_POS_RAND_RE = re.compile(r"\b(random\w*|split\w*|rct)\b", re.IGNORECASE)
_NEG_RAND_RE = re.compile(
    r"\b(non-?random\w*|not\s+random\w*|without\s+random\w*|observational|manual|sequential)\b",
    re.IGNORECASE,
)
_GEO_MATCH_RE = re.compile(r"\bgeo[_ -]?match\b", re.IGNORECASE)


def _is_randomized_method(assignment_method: str | None) -> bool:
    text = (assignment_method or "").strip()
    if not text:
        return False
    if _NEG_RAND_RE.search(text):
        return False
    if _GEO_MATCH_RE.search(text) and not re.search(r"\b(random\w*|rct)\b", text, re.IGNORECASE):
        return False
    return bool(_POS_RAND_RE.search(text))


def get_ab_tests(case_id: str, as_of: str) -> dict[str, Any]:
    """Completed comparisons (arm deliveries + design text) available by as_of."""
    validate_date(as_of)
    get_request(case_id)  # KeyError for unknown case

    scope_by_id = {s["scope_id"]: s for s in scopes_for_case(case_id)}
    delivery_by_id: dict[str, dict[str, Any]] = {}
    for scope_id in scope_by_id:
        for delivery in deliveries_for_scope(scope_id):
            delivery_by_id[delivery["delivery_id"]] = delivery

    placeholders = ",".join("?" * len(delivery_by_id)) or "''"
    if delivery_by_id:
        rows = fetchall(
            "ab_tests.sqlite",
            f"SELECT * FROM ab_tests WHERE delivery_id IN ({placeholders}) "
            "ORDER BY comparison_id, arm_id",
            tuple(delivery_by_id),
        )
    else:
        rows = []

    ads = {a["ad_id"]: a for a in fetchall("ads.sqlite", "SELECT * FROM ads")}

    comparisons: dict[str, dict[str, Any]] = {}
    all_methods: dict[str, list[str | None]] = {}
    all_held_fixed: dict[str, list[str | None]] = {}
    for row in rows:
        delivery = delivery_by_id[row["delivery_id"]]
        included = row["reported_on"] <= as_of and delivery["delivery_date"] <= as_of
        cid = row["comparison_id"]
        all_methods.setdefault(cid, []).append(row.get("assignment_method"))
        all_held_fixed.setdefault(cid, []).append(row.get("held_fixed"))
        comp = comparisons.setdefault(
            cid,
            {
                "comparison_id": cid,
                "reported_on": row["reported_on"],
                "arms": [],
                "excluded_arms": [],
                "changed_elements": [],
                "held_fixed_texts": [],
            },
        )
        comp["reported_on"] = max(comp["reported_on"], row["reported_on"])
        if not included:
            comp["excluded_arms"].append(
                {
                    "arm_id": row["arm_id"],
                    "delivery_id": row["delivery_id"],
                    "reported_on": row["reported_on"],
                    "delivery_date": delivery["delivery_date"],
                }
            )
            continue
        ad = ads.get(delivery["ad_id"], {})
        comp["arms"].append(
            {
                "arm_id": row["arm_id"],
                "delivery_id": row["delivery_id"],
                "ad_variant_id": delivery["ad_id"],
                "ad_source": ad.get("ad_source"),
                "scope_id": delivery["scope_id"],
                "scope_eligible": scope_by_id[delivery["scope_id"]]["eligible"] == 1,
                "delivery_date": delivery["delivery_date"],
                "spend_usd": float(delivery["spend_usd"]),
                "assignment_method": row["assignment_method"],
                "changed_element": row["changed_element"],
                "held_fixed": row["held_fixed"],
            }
        )
        if row["changed_element"] not in comp["changed_elements"]:
            comp["changed_elements"].append(row["changed_element"])
        if row["held_fixed"] not in comp["held_fixed_texts"]:
            comp["held_fixed_texts"].append(row["held_fixed"])

    out = []
    for comp in comparisons.values():
        cid = comp["comparison_id"]
        comp["excluded_arm_count"] = len(comp["excluded_arms"])
        comp["complete_as_of"] = comp["excluded_arm_count"] == 0 and len(comp["arms"]) >= 2
        methods = [a.get("assignment_method") for a in comp["arms"]] or all_methods.get(cid, [])
        comp["is_randomized"] = bool(methods) and all(_is_randomized_method(m) for m in methods)
        held = comp["held_fixed_texts"] or all_held_fixed.get(cid, [])
        caveats: list[str] = []
        if not comp["complete_as_of"]:
            caveats.append("incomplete_as_of")
        if not comp["is_randomized"]:
            caveats.append("non_randomized_assignment")
        if not held or any(not (h or "").strip() for h in held):
            caveats.append("missing_held_fixed")
        comp["comparison_caveats"] = caveats
        if comp["arms"] or comp["excluded_arms"]:
            out.append(comp)
    out.sort(key=lambda c: c["comparison_id"])
    return {"case_id": case_id, "as_of": as_of, "comparisons": out}
