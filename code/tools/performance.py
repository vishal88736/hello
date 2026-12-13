"""Tool 3: performance metrics per (ad, scope), strictly by ``as_of``.

Formulas below were reverse-derived from, and verified exactly against, all
270 decision-metric entries in the 37 worked samples (code/SPEC.md §2/§3):

- Entry set: every (ad_id, scope_id) delivered in a scope with
  ``eligible = 1`` for the case (``delivery_date <= as_of``).
- Spend: sum of ``delivery_report.spend_usd`` over those deliveries.
- Qualifying outcomes: per delivery, the latest outcome snapshot with
  ``event = success_event``, ``stage = 'outcome'``, ``reported_on <= as_of``.
  Snapshots supersede (pending NULL-count rows are replaced by the settled
  row); summing snapshots would double-count a cohort.
- Secondary rate: per delivery, the latest secondary snapshot with
  ``metric = secondary_metric`` and ``reported_on <= as_of``. The window is
  closed only when that row has a numerator and (settles_on IS NULL or
  settles_on <= as_of). Rate = round(100 * sum(num) / sum(den), 2) with
  Python round-half-even, which matches all 206 sample values including
  9 exact .005 tie cases.
- Primary: cost_per_outcome = round(spend / qualifying, 2);
  max_confirmed_outcomes = qualifying count;
  net_value = qualifying * unit_value - qualifying * incentive - spend,
  where unit_value is the request outcome_value_usd, else the per-ad signed
  contribution terms published in the question (effective on/before as_of).

Pending vs zero: an unclosed window or missing snapshot yields value None
(status pending/partial_window/unavailable) — never 0. A confirmed snapshot
with numerator/count 0 yields numeric 0.0/0 with status confirmed.
"""

from __future__ import annotations

import re
from typing import Any

from ._db import (
    deliveries_for_scope,
    fetchall,
    float_or_none,
    get_request,
    latest_report,
    scopes_for_case,
    validate_date,
)

_SIGNED_TERM_RE = re.compile(r"\$(-?\d+(?:\.\d+)?)\b[^$]{0,60}?for\s+(ad_\d+)")
_EFFECTIVE_RE = re.compile(r"effective on\s+(\d{4}-\d{2}-\d{2})")


def _signed_terms_from_question(question: str, as_of: str) -> dict[str, float]:
    """Per-ad signed contribution ($/qualifying unit) stated in the question.

    Only the explicit "signed contribution terms published and effective on
    <date> are $X per qualifying unit for <ad> and $Y for <ad>" construction
    is parsed, and only when the effective date is on/before ``as_of``.
    Returns {} when no such terms are stated (net_value then unavailable).
    """
    idx = question.lower().find("signed contribution terms")
    if idx < 0:
        return {}
    sentence = question[idx:]
    eff = _EFFECTIVE_RE.search(sentence)
    if eff and eff.group(1) > as_of:
        return {}
    terms: dict[str, float] = {}
    for amount, ad_id in _SIGNED_TERM_RE.findall(sentence):
        terms[ad_id] = float(amount)
    return terms


def _delivery_outcome(delivery_id: str, success_event: str, as_of: str) -> dict[str, Any]:
    rows = [
        r
        for r in fetchall(
            "outcome_reports.sqlite",
            "SELECT * FROM outcome_reports WHERE delivery_id = ? AND event = ? AND stage = 'outcome'",
            (delivery_id, success_event),
        )
        if r["reported_on"] <= as_of
    ]
    latest = latest_report(rows, "report_id")
    if latest is None:
        return {"status": "unavailable", "count": None, "report_id": None,
                "reported_on": None, "settles_on": None}
    if latest["count"] is None:
        return {"status": "pending", "count": None, "report_id": latest["report_id"],
                "reported_on": latest["reported_on"], "settles_on": latest["settles_on"]}
    return {"status": "confirmed", "count": int(latest["count"]),
            "report_id": latest["report_id"], "reported_on": latest["reported_on"],
            "settles_on": latest["settles_on"]}


def _delivery_secondary(delivery_id: str, metric: str, as_of: str) -> dict[str, Any]:
    rows = [
        r
        for r in fetchall(
            "secondary_reports.sqlite",
            "SELECT * FROM secondary_reports WHERE delivery_id = ? AND metric = ?",
            (delivery_id, metric),
        )
        if r["reported_on"] <= as_of
    ]
    latest = latest_report(rows, "report_id")
    base = {"report_id": None, "reported_on": None, "settles_on": None,
            "numerator": None, "denominator": None, "window_days": None}
    if latest is None:
        return {"status": "unavailable", **base}
    base.update(
        report_id=latest["report_id"],
        reported_on=latest["reported_on"],
        settles_on=latest["settles_on"],
        numerator=latest["numerator"],
        denominator=latest["denominator"],
        window_days=latest["window_days"],
    )
    window_closed = latest["numerator"] is not None and (
        latest["settles_on"] is None or latest["settles_on"] <= as_of
    )
    if not window_closed or latest["denominator"] is None:
        # Numerator present but denominator missing cannot form a rate.
        status = "pending" if latest["numerator"] is None or (
            latest["settles_on"] is not None and latest["settles_on"] > as_of
        ) else "unavailable"
        return {"status": status, **base}
    return {"status": "confirmed", **base}


def _aggregate_status(statuses: list[str]) -> str:
    """confirmed = all; pending = none confirmed + some pending;
    unavailable = none confirmed/pending; otherwise partial_window."""
    if statuses and all(s == "confirmed" for s in statuses):
        return "confirmed"
    if any(s == "confirmed" for s in statuses):
        return "partial_window"
    if any(s == "pending" for s in statuses):
        return "pending"
    return "unavailable"


def get_performance_metrics(case_id: str, as_of: str) -> dict[str, Any]:
    """Exact primary/secondary/spend/count metrics per (ad, eligible scope).

    Strict cutoff: deliveries with delivery_date > as_of, outcome/secondary
    snapshots with reported_on > as_of are excluded entirely. Raises
    KeyError for an unknown case_id, ValueError for a malformed as_of.
    """
    validate_date(as_of)
    request = get_request(case_id)
    objective = request["objective"]
    success_event = request["success_event"]
    secondary_metric = request["secondary_metric"]
    operator = request["secondary_operator"]
    limit = float(request["secondary_limit_pct"])
    outcome_value = float_or_none(request["outcome_value_usd"])
    incentive = float_or_none(request["incentive_cost_usd"]) or 0.0
    signed_terms = _signed_terms_from_question(request["question"], as_of)

    ads = {
        a["ad_id"]: a
        for a in fetchall("ads.sqlite", "SELECT * FROM ads")
    }

    eligible_scopes = [s for s in scopes_for_case(case_id) if s["eligible"] == 1]
    ineligible_ids = [
        s["scope_id"] for s in scopes_for_case(case_id) if s["eligible"] != 1
    ]

    metrics: list[dict[str, Any]] = []
    for scope in eligible_scopes:
        by_ad: dict[str, list[dict[str, Any]]] = {}
        for delivery in deliveries_for_scope(scope["scope_id"]):
            if delivery["delivery_date"] <= as_of:
                by_ad.setdefault(delivery["ad_id"], []).append(delivery)

        for ad_id in sorted(by_ad):
            deliveries = sorted(by_ad[ad_id], key=lambda d: d["delivery_id"])
            details: list[dict[str, Any]] = []
            for delivery in deliveries:
                details.append(
                    {
                        "delivery_id": delivery["delivery_id"],
                        "delivery_date": delivery["delivery_date"],
                        "spend_usd": float(delivery["spend_usd"]),
                        "impressions": delivery["impressions"],
                        "clicks": delivery["clicks"],
                        "outcome": _delivery_outcome(
                            delivery["delivery_id"], success_event, as_of
                        ),
                        "secondary": _delivery_secondary(
                            delivery["delivery_id"], secondary_metric, as_of
                        ),
                    }
                )

            spend_total = float(sum(d["spend_usd"] for d in details))
            confirmed_d = [d for d in details if d["outcome"]["status"] == "confirmed"]
            primary_status = _aggregate_status([d["outcome"]["status"] for d in details])
            qualifying: int | None = (
                int(sum(d["outcome"]["count"] or 0 for d in confirmed_d))
                if confirmed_d
                else None
            )
            spend_basis = float(sum(d["spend_usd"] for d in confirmed_d))

            unit_value: float | None = None
            valuation_source: str | None = None
            if objective == "net_value":
                if outcome_value is not None:
                    unit_value, valuation_source = outcome_value, "request_outcome_value_usd"
                elif ad_id in signed_terms:
                    unit_value, valuation_source = signed_terms[ad_id], "question_signed_terms"

            primary_unit = "count" if objective == "max_confirmed_outcomes" else "USD"
            primary_value: float | int | None = None
            effective_primary_status = primary_status
            if qualifying is not None:
                if objective == "cost_per_outcome":
                    if qualifying > 0:
                        primary_value = round(spend_basis / qualifying, 2)
                    else:
                        effective_primary_status = "unavailable"
                elif objective == "max_confirmed_outcomes":
                    primary_value = qualifying
                elif objective == "net_value":
                    if unit_value is None:
                        effective_primary_status = "unavailable"
                    else:
                        primary_value = round(
                            qualifying * unit_value - qualifying * incentive - spend_basis, 2
                        )
                else:  # pragma: no cover - objective vocabulary is closed in the data
                    effective_primary_status = "unavailable"

            confirmed_s = [d for d in details if d["secondary"]["status"] == "confirmed"]
            secondary_status = _aggregate_status(
                [d["secondary"]["status"] for d in details]
            )
            numerator: int | None = None
            denominator: int | None = None
            secondary_value: float | None = None
            meets_limit: bool | None = None
            if confirmed_s:
                numerator = int(sum(d["secondary"]["numerator"] or 0 for d in confirmed_s))
                denominator = int(
                    sum(d["secondary"]["denominator"] or 0 for d in confirmed_s)
                )
                if denominator > 0:
                    secondary_value = round(100 * numerator / denominator, 2)
                    if secondary_status == "confirmed":
                        # Internal consistency: judge the reported (rounded) value.
                        meets_limit = (
                            secondary_value <= limit
                            if operator == "<="
                            else secondary_value >= limit
                            if operator == ">="
                            else None
                        )
                else:
                    secondary_status = "unavailable"
                    numerator = denominator = None
            windows = sorted(
                {d["secondary"]["window_days"] for d in details
                 if d["secondary"]["window_days"] is not None}
            )

            ad_row = ads.get(ad_id, {})
            metrics.append(
                {
                    "ad_variant_id": ad_id,
                    "scope": {"scope_id": scope["scope_id"]},
                    "ad_source": ad_row.get("ad_source"),
                    "ad_campaign_id": ad_row.get("campaign_id"),
                    "delivery_ids": [d["delivery_id"] for d in details],
                    "spend_usd": spend_total,
                    "qualifying_outcomes": qualifying,
                    "primary": {
                        "name": objective,
                        "value": primary_value,
                        "unit": primary_unit,
                        "status": effective_primary_status,
                    },
                    "secondary": {
                        "name": secondary_metric,
                        "value": secondary_value,
                        "unit": "percent",
                        "status": secondary_status,
                        "operator": operator,
                        "limit": limit,
                        "meets_limit": meets_limit,
                        "numerator": numerator,
                        "denominator": denominator,
                        "window_days": windows[0] if len(windows) == 1 else None,
                        "window_days_all": windows,
                    },
                    "valuation": {
                        "unit_value_usd": unit_value,
                        "incentive_cost_usd": incentive if incentive else None,
                        "source": valuation_source,
                        "spend_basis_usd": spend_basis,
                    },
                    "delivery_details": details,
                }
            )

    return {
        "case_id": case_id,
        "campaign_id": request["campaign_id"],
        "as_of": as_of,
        "request_as_of": request["as_of"],
        "objective": objective,
        "success_event": success_event,
        "secondary_metric": secondary_metric,
        "secondary_operator": operator,
        "secondary_limit_pct": limit,
        "outcome_value_usd": outcome_value,
        "incentive_cost_usd": float_or_none(request["incentive_cost_usd"]),
        "metrics": metrics,
        "excluded_ineligible_scope_ids": ineligible_ids,
    }
