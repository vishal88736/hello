"""Tool 2: eligible scopes, scope caps, and ad-specific limits for a case.

Semantics verified against the 37 worked samples (see code/SPEC.md):
- ``decision_metrics_json`` covers exactly the deliveries in scopes with
  ``eligible = 1`` for the case; scopes with eligible 0/NULL never appear.
- ``ad_limits`` rows are temporal snapshots per (scope_id, ad_id): the
  applicable row at a cutoff is the latest row with
  ``effective_on <= as_of`` AND ``reported_on <= as_of``. Sample binding rows
  sit exactly on as_of and cap the ground-truth allocation to the dollar.
- ``max_spend_usd`` is never NULL in the supplied data (0 is a real cap).
"""

from __future__ import annotations

from typing import Any

from ._db import _id_number, fetchall, get_request, scopes_for_case, validate_date


def get_applicable_ad_limit(scope_id: str, ad_id: str, as_of: str) -> dict[str, Any] | None:
    """Latest ad-limit row for (scope, ad) effective and reported by ``as_of``."""
    validate_date(as_of)
    rows = fetchall(
        "ad_limits.sqlite",
        "SELECT * FROM ad_limits WHERE scope_id = ? AND ad_id = ? "
        "AND effective_on <= ? AND reported_on <= ?",
        (scope_id, ad_id, as_of, as_of),
    )
    if not rows:
        return None
    return max(rows, key=lambda r: (r["reported_on"], r["effective_on"], _id_number(r["limit_id"])))


def get_eligible_scopes_and_limits(
    case_id: str, as_of: str | None = None
) -> dict[str, Any]:
    """Eligible scopes (+ ineligible traps, separately) and their ad caps.

    ``as_of`` defaults to the request's own ``as_of`` cutoff; ad-limit
    snapshots after that date are excluded from ``applicable_ad_limits``
    (all rows remain visible under ``ad_limits_all`` for transparency).
    """
    request = get_request(case_id)
    cutoff = validate_date(as_of or request["as_of"], "as_of")

    eligible: list[dict[str, Any]] = []
    ineligible: list[dict[str, Any]] = []
    for scope in scopes_for_case(case_id):
        entry: dict[str, Any] = {
            "scope_id": scope["scope_id"],
            "case_id": scope["case_id"],
            "country": scope["country"],
            "region": scope["region"],
            "audience": scope["audience"],
            "platform": scope["platform"],
            "channel": scope["channel"],
            "device": scope["device"],
            "os": scope["os"],
            "language": scope["language"],
            "age_band": scope["age_band"],
            "eligible_raw": scope["eligible"],
            "eligible": scope["eligible"] == 1,
            "max_spend_usd": scope["max_spend_usd"],
        }
        (eligible if entry["eligible"] else ineligible).append(entry)

    for entry in eligible:
        all_rows = fetchall(
            "ad_limits.sqlite",
            "SELECT * FROM ad_limits WHERE scope_id = ? ORDER BY reported_on, limit_id",
            (entry["scope_id"],),
        )
        applicable: dict[str, Any] = {}
        for row in all_rows:
            if row["effective_on"] <= cutoff and row["reported_on"] <= cutoff:
                key = (row["reported_on"], row["effective_on"], _id_number(row["limit_id"]))
                current = applicable.get(row["ad_id"])
                if current is None or key > (
                    current["reported_on"],
                    current["effective_on"],
                    _id_number(current["limit_id"]),
                ):
                    applicable[row["ad_id"]] = row
        entry["ad_limits_all"] = all_rows
        entry["applicable_ad_limits"] = applicable

    return {
        "case_id": case_id,
        "campaign_id": request["campaign_id"],
        "as_of_used": cutoff,
        "request_as_of": request["as_of"],
        "scopes": eligible,
        "ineligible_scopes": ineligible,
    }
