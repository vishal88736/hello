"""Multimodal campaign agent orchestrator (Phase 3).

Per case, in disciplined order:
  a) fetch brief, scopes/caps, as_of-filtered metrics, A/B tests via tools;
  b) call the creative inspector ONLY when triggered (A/B variant comparison,
     video drop-off, explicit creative question, or near-tied variants);
  c) one structured-output LLM planner call over a compact evidence packet
     (all arithmetic/caps precomputed by tools; decision_metrics are
     assembled deterministically from tool output, never LLM arithmetic);
  d) validate_plan; on errors feed the exact errors back to the LLM for up
     to 2 self-correction retries.
Every step is recorded in a per-case trace dict (written by main.py).
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from llm_client import LLMClient, LLMError, LLMResult
from tools import (
    get_ab_tests,
    get_ad_creatives,
    get_campaign_brief,
    get_eligible_scopes_and_limits,
    get_performance_metrics,
    greedy_allocation_suggestion,
    validate_plan,
)
from tools.creative_inspector import inspect_creatives_for_case

PLANNER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["allocations", "creative_recommendations", "comparisons", "evidence_refs", "rationale"],
    "properties": {
        "allocations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["ad_variant_id", "scope_id", "allocation_usd"],
                "properties": {
                    "ad_variant_id": {"type": "string"},
                    "scope_id": {"type": "string"},
                    "allocation_usd": {"type": "number"},
                },
            },
        },
        "creative_recommendations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["ad_variant_id", "element", "proposed_change"],
                "properties": {
                    "ad_variant_id": {"type": ["string", "null"]},
                    "element": {"type": "string"},
                    "proposed_change": {"type": "string"},
                    "reference": {"type": "string"},
                    "reason": {"type": "string"},
                    "source_id": {"type": "string"},
                },
            },
        },
        "comparisons": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["status", "comparison_id", "arms", "varied", "held_fixed"],
                "properties": {
                    "status": {"type": "string", "enum": ["analyzed", "proposed"]},
                    "comparison_id": {"type": ["string", "null"]},
                    "arms": {"type": "array", "items": {"type": "string"}},
                    "varied": {"type": "array", "items": {"type": "string"}},
                    "held_fixed": {"type": "array", "items": {"type": "string"}},
                    "finding": {"type": "string"},
                    "decision_rule": {"type": "string"},
                    "estimated_cost_usd": {"type": "number"},
                    "available_for_test_usd": {"type": "number"},
                    "fits_budget": {"type": "boolean"},
                    "fits_deadline": {"type": "boolean"},
                },
            },
        },
        "evidence_refs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["source_id", "detail"],
                "properties": {
                    "source_id": {"type": "string"},
                    "detail": {"type": "string"},
                },
            },
        },
        "rationale": {"type": "string"},
    },
}

PROMPT_VERSION = "planner-v9"

_CREATIVE_QUESTION_RE = re.compile(
    r"\b(video|image|picture|photo|copy|headline|cta|call to action|opening|hook|scene|"
    r"creative|thumbnail|edit|re-?cut|look|visual)\b",
    re.IGNORECASE,
)


def _primary_rank_key(entry: dict[str, Any]) -> tuple[float, Any]:
    """Sort key: best-first per objective (lower cpo / higher net or count)."""
    prim = entry["primary"]
    value = prim["value"]
    if value is None:
        return (1, 0.0)
    if prim["name"] == "cost_per_outcome":
        return (0, float(value))
    return (0, -float(value))


def _fundable(entry: dict[str, Any]) -> bool:
    sec = entry["secondary"]
    return (
        entry["primary"]["status"] == "confirmed"
        and sec["status"] == "confirmed"
        and sec["meets_limit"] is True
    )


def needs_creative_inspection(
    request: dict[str, Any],
    metrics: list[dict[str, Any]],
    ab_comparisons: list[dict[str, Any]],
    case_creatives: list[dict[str, Any]],
    as_of: str | None = None,
) -> tuple[bool, str, list[str]]:
    """Deterministic trigger for creative inspection (max 3 ads, priority-ordered)."""
    cutoff = as_of or request.get("as_of")
    fundable = [m for m in metrics if _fundable(m)]
    ranked = sorted(fundable or metrics, key=_primary_rank_key)
    top_ads: list[str] = []
    for m in ranked:
        if m["ad_variant_id"] not in top_ads:
            top_ads.append(m["ad_variant_id"])

    reasons: list[str] = []
    ads: list[str] = []

    def add(ad_ids: list[str]) -> None:
        for a in ad_ids:
            if a not in ads and len(ads) < 3:
                ads.append(a)

    complete_abs = [c for c in ab_comparisons if c.get("complete_as_of")]
    if complete_abs:
        reasons.append("completed A/B comparison present: inspect arm creatives to explain the result")
        for comp in complete_abs:
            add([arm["ad_variant_id"] for arm in comp["arms"]])

    # Video drop-off on a top candidate (as_of-filtered segments only).
    dropoff_ads: list[str] = []
    for creative in case_creatives:
        if creative["ad_variant_id"] not in top_ads[:3]:
            continue
        for seg in creative.get("video_segments") or []:
            if cutoff and (not seg.get("reported_on") or seg["reported_on"] > cutoff):
                continue
            start = seg.get("playbacks_at_start") or 0
            end = seg.get("playbacks_at_end") or 0
            if start >= 200 and end / start < 0.5:
                dropoff_ads.append(creative["ad_variant_id"])
                break
    if dropoff_ads:
        reasons.append("video segment playback drop-off (>50% within a segment) on a leading variant")
        add(dropoff_ads)

    if _CREATIVE_QUESTION_RE.search(request.get("question") or ""):
        reasons.append("question asks about creative/copy/image/video")
        add(top_ads[:3])

    # Near-tied fundable variants in the same scope with different media/copy.
    by_scope: dict[str, list[dict[str, Any]]] = {}
    for m in fundable:
        by_scope.setdefault(m["scope"]["scope_id"], []).append(m)
    media_by_ad = {c["ad_variant_id"]: c for c in case_creatives}
    for scope_id, entries in by_scope.items():
        if len(entries) < 2:
            continue
        entries.sort(key=_primary_rank_key)
        a, b = entries[0], entries[1]
        va, vb = a["primary"]["value"], b["primary"]["value"]
        if va and vb and abs(float(va) - float(vb)) / max(float(va), float(vb)) < 0.2:
            ca, cb = media_by_ad.get(a["ad_variant_id"]), media_by_ad.get(b["ad_variant_id"])
            if ca and cb and (ca.get("media_type") != cb.get("media_type") or ca.get("ad_copy") != cb.get("ad_copy")):
                reasons.append(f"near-tied variants in scope {scope_id} with different creative")
                add([a["ad_variant_id"], b["ad_variant_id"]])
                break

    return bool(ads), "; ".join(reasons), ads


def _tool_call(trace: dict[str, Any], name: str, args: dict[str, Any], fn) -> Any:
    start = time.time()
    output = fn()
    trace["tool_calls"].append(
        {
            "tool": name,
            "args": args,
            "latency_s": round(time.time() - start, 3),
            "output": output,
        }
    )
    return output


def _compact_inspection(record: dict[str, Any]) -> dict[str, Any]:
    raw_ins = record.get("inspection")
    if isinstance(raw_ins, dict):
        compact_ins = {
            k: raw_ins[k]
            for k in (
                "copy_summary",
                "cta_meaning",
                "visible_text",
                "opening_description",
                "product_or_brand_visible",
                "strengths",
                "weaknesses",
                "timestamp_refs",
            )
            if k in raw_ins and raw_ins[k] not in (None, [], "")
        }
    else:
        compact_ins = raw_ins
    out: dict[str, Any] = {
        "ad_id": record.get("ad_id"),
        "media_type": record.get("media_type"),
        "inspection": compact_ins,
    }
    if record.get("frame_timestamps_s"):
        out["frame_timestamps_s"] = record["frame_timestamps_s"]
    if record.get("error"):
        out["error"] = record["error"]
    return out


def _ineligible_delivery_summaries(
    case_id: str, as_of: str, success_event: str, ineligible_scope_ids: list[str]
) -> list[dict[str, Any]]:
    """Trap evidence: deliveries in ineligible scopes (never fundable).

    Lets the planner correctly explain e.g. a copied count that came from an
    ineligible audience, instead of guessing from eligible-scope metrics.
    """
    from tools._db import deliveries_for_scope, fetchall, latest_report

    summaries: list[dict[str, Any]] = []
    for scope_id in ineligible_scope_ids:
        for delivery in deliveries_for_scope(scope_id):
            rows = [
                r
                for r in fetchall(
                    "outcome_reports.sqlite",
                    "SELECT * FROM outcome_reports WHERE delivery_id = ? AND event = ? AND stage = 'outcome'",
                    (delivery["delivery_id"], success_event),
                )
                if r["reported_on"] <= as_of
            ]
            latest = latest_report(rows, "report_id")
            summaries.append(
                {
                    "scope_id": scope_id,
                    "delivery_id": delivery["delivery_id"],
                    "ad_variant_id": delivery["ad_id"],
                    "delivery_date": delivery["delivery_date"],
                    "spend_usd": float(delivery["spend_usd"]),
                    "qualifying_outcomes_latest_by_as_of": latest["count"] if latest else None,
                    "outcome_report_id": latest["report_id"] if latest else None,
                }
            )
    return summaries


def _build_packet(
    request: dict[str, Any],
    brief: dict[str, Any],
    scopes_result: dict[str, Any],
    metrics_result: dict[str, Any],
    ab_result: dict[str, Any],
    inspections: list[dict[str, Any]],
    case_creatives: list[dict[str, Any]] | None = None,
    greedy_suggestion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metrics_by_pair = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m for m in metrics_result["metrics"]
    }
    ab_compact = []
    for comp in ab_result["comparisons"]:
        arms = []
        for arm in comp["arms"]:
            entry = metrics_by_pair.get((arm["ad_variant_id"], arm["scope_id"]))
            arms.append(
                {
                    "arm_id": arm["arm_id"],
                    "ad_variant_id": arm["ad_variant_id"],
                    "scope_id": arm["scope_id"],
                    "delivery_id": arm["delivery_id"],
                    "spend_usd": arm["spend_usd"],
                    "assignment_method": (arm.get("assignment_method") or "")[:300],
                    "primary": (
                        {"value": entry["primary"]["value"], "status": entry["primary"]["status"]}
                        if entry else None
                    ),
                    "secondary": (
                        {
                            k: entry["secondary"][k]
                            for k in ("value", "status", "meets_limit", "numerator", "denominator")
                            if entry["secondary"].get(k) is not None or k in ("value", "status", "meets_limit")
                        }
                        if entry else None
                    ),
                    "qualifying_outcomes": entry["qualifying_outcomes"] if entry else None,
                }
            )
        ab_compact.append(
            {
                "comparison_id": comp["comparison_id"],
                "complete_as_of": comp["complete_as_of"],
                "excluded_arm_count": comp.get("excluded_arm_count", len(comp.get("excluded_arms") or [])),
                "is_randomized": comp.get("is_randomized"),
                "comparison_caveats": comp.get("comparison_caveats") or [],
                "reported_on": comp["reported_on"],
                "arms": arms,
                "changed_elements": [c[:400] for c in comp["changed_elements"]],
                "held_fixed_texts": [h[:300] for h in comp["held_fixed_texts"]],
            }
        )

    allowed_source_ids: list[str] = [request["case_id"], brief["campaign_id"]]
    for scope in scopes_result["scopes"] + scopes_result["ineligible_scopes"]:
        allowed_source_ids.append(scope["scope_id"])
    for entry in metrics_result["metrics"]:
        for det in entry["delivery_details"]:
            for key in ("outcome", "secondary"):
                rid = det[key].get("report_id")
                if rid:
                    allowed_source_ids.append(rid)
    for comp in ab_result["comparisons"]:
        allowed_source_ids.append(comp["comparison_id"])
        for arm in comp["arms"]:
            allowed_source_ids.append(arm["delivery_id"])
    for scope in scopes_result["scopes"]:
        for row in (scope.get("applicable_ad_limits") or {}).values():
            allowed_source_ids.append(row["limit_id"])
        for row in scope.get("ad_limits_all") or []:
            allowed_source_ids.append(row["limit_id"])
    for ins in inspections:
        allowed_source_ids.append(ins.get("ad_id"))
        for seg in ins.get("video_segments") or []:
            if seg.get("segment_report_id"):
                allowed_source_ids.append(seg["segment_report_id"])

    goal_text = (brief["sections"].get("What the campaign is about") or "")[:500]
    ineligible_ids = [s["scope_id"] for s in scopes_result["ineligible_scopes"]]
    ineligible_deliveries = _ineligible_delivery_summaries(
        request["case_id"],
        request["as_of"],
        request["success_event"],
        ineligible_ids,
    )
    compact_metrics = []
    is_net_value = request.get("objective") == "net_value"
    for m in metrics_result["metrics"]:
        sec_compact: dict[str, Any] = {
            "value": m["secondary"]["value"],
            "status": m["secondary"]["status"],
            "meets_limit": m["secondary"]["meets_limit"],
        }
        if m["secondary"].get("numerator") is not None:
            sec_compact["numerator"] = m["secondary"]["numerator"]
            sec_compact["denominator"] = m["secondary"]["denominator"]
        m_row: dict[str, Any] = {
            "ad_variant_id": m["ad_variant_id"],
            "scope_id": m["scope"]["scope_id"],
            "ad_source": m.get("ad_source"),
            "delivery_ids": m["delivery_ids"],
            "spend_usd": m["spend_usd"],
            "qualifying_outcomes": m["qualifying_outcomes"],
            "primary": {"value": m["primary"]["value"], "status": m["primary"]["status"]},
            "secondary": sec_compact,
            "fundable_now": _fundable(m),
        }
        if is_net_value and m.get("valuation"):
            val = m["valuation"]
            m_row["valuation"] = {
                k: val[k] for k in ("unit_value_usd", "incentive_cost_usd", "spend_basis_usd")
                if val.get(k) is not None
            }
        compact_metrics.append(m_row)

    packet: dict[str, Any] = {
        "request": {
            "case_id": request["case_id"],
            "campaign_id": request["campaign_id"],
            "question": request["question"],
            "as_of": request["as_of"],
            "decision_deadline": request["decision_deadline"],
            "budget_usd": float(request["budget_usd"]),
            "objective": request["objective"],
            "success_event": request["success_event"],
            "secondary_metric": request["secondary_metric"],
            "secondary_operator": request["secondary_operator"],
            "secondary_limit_pct": float(request["secondary_limit_pct"]),
            **(
                {"outcome_value_usd": metrics_result["outcome_value_usd"]}
                if metrics_result["outcome_value_usd"] is not None else {}
            ),
            **(
                {"incentive_cost_usd": metrics_result["incentive_cost_usd"]}
                if metrics_result["incentive_cost_usd"] is not None else {}
            ),
        },
        "brief": {
            "title": brief["title"],
            "goal": goal_text,
            "primary_metric_text": brief["primary_metric_text"],
            "qualifying_outcome_text": brief["qualifying_outcome_text"],
            "budget_lines": brief["budget_lines"],
        },
        "eligible_scopes": [
            {
                "scope_id": s["scope_id"],
                "country": s["country"],
                "region": s["region"],
                "audience": s["audience"],
                "platform": s["platform"],
                "channel": s["channel"],
                "language": s["language"],
                "device": s["device"],
                "os": s["os"],
                "age_band": s["age_band"],
                "max_spend_usd": s["max_spend_usd"],
                "applicable_ad_caps": {
                    ad_id: (
                        {"max_spend_usd": row["max_spend_usd"], "remaining_capacity": row["remaining_capacity"]}
                        if row.get("remaining_capacity") is not None
                        else row["max_spend_usd"]
                    )
                    for ad_id, row in (s.get("applicable_ad_limits") or {}).items()
                },
            }
            for s in scopes_result["scopes"]
        ],
        "ineligible_scope_ids": ineligible_ids,
        "metrics": compact_metrics,
        "greedy_allocation_suggestion": (
            {
                "allocations": [
                    {
                        "ad_variant_id": a["ad_variant_id"],
                        "scope_id": a["scope"]["scope_id"],
                        "allocation_usd": a["allocation_usd"],
                    }
                    for a in greedy_suggestion["allocations"]
                ],
                "unallocated_budget_usd": greedy_suggestion["unallocated_budget_usd"],
                "ranking": [
                    f"{r['ad_variant_id']}@{r['scope_id']}:{r['primary_value']}"
                    for r in greedy_suggestion["ranking"]
                ],
                "headroom": greedy_suggestion.get("headroom"),
                "funded_totals": greedy_suggestion.get("funded_totals"),
            }
            if greedy_suggestion
            else None
        ),
        "ad_copies": {
            c["ad_variant_id"]: {
                "ad_copy": c.get("ad_copy"),
                "cta": c.get("cta"),
                "media_type": c.get("media_type"),
            }
            for c in (case_creatives or [])
            if c["ad_variant_id"] in {m["ad_variant_id"] for m in metrics_result["metrics"]}
        },
        "allowed_evidence_source_ids": sorted({s for s in allowed_source_ids if s}),
    }
    if ab_compact:
        packet["ab_tests"] = ab_compact
    if ineligible_deliveries:
        packet["ineligible_scope_deliveries"] = ineligible_deliveries
    if inspections:
        packet["creative_inspections"] = [_compact_inspection(i) for i in inspections]
    return packet


_SYSTEM_PROMPT = """You are the planning brain of a marketing-campaign agent. Receive a JSON evidence packet from deterministic tools and output the plan JSON. Never invent numbers or redo tool arithmetic.

HARD RULES:
1. Fund ONLY pairs in `metrics` with `fundable_now=true` (`primary.status="confirmed"`, `secondary.status="confirmed"`, `secondary.meets_limit=true`) in eligible scopes, within `max_spend_usd`, `applicable_ad_caps`, and `remaining_capacity`. Never fund peer ads (`ad_source!="campaign"`).
2. `allocation_usd` must be positive numbers summing to <= `budget_usd`; leave unsupported budget unallocated (system recomputes `unallocated_budget_usd`).
2b. `greedy_allocation_suggestion` is a constraint-feasible mathematical baseline matching greedy efficiency ranking and cumulative caps. Use its `allocations` verbatim UNLESS `request.question` explicitly specifies a different structure (named spend order, fixed amounts, full-budget/single reservation block, priced A/B test holdback, at-most-one rule, minimum-outcome threshold, or signed-term calculation). When overriding greedy, compute adjustments cleanly from the packet's building-block metrics (`spend_usd`, `qualifying_outcomes`, `incentive_cost_usd`, and `headroom`: `remaining_scope_cap_usd`, `remaining_ad_cap_usd`, `remaining_capacity_usd`), obey all hard caps and `as_of`, and cite the question instruction in `rationale`. If `question` says book at most one option and neither has positive value, allocate nothing.
3. Pending (`value=null`) is NOT zero and NOT a pass: never fund unconfirmed/pending/partial/unavailable pairs; explain pending arrival dates if in packet/question. `ineligible_scope_deliveries` are trap records—never fund them; when `question` cites a copied count, tie it to its ineligible delivery and explain why it is unbookable.
4. `creative_recommendations`: include ONLY when `question` asks for a creative edit/test/new creative, or inspections/AB identify an element to change/test (never for pure keep/diagnose notes). Always emit one matching any `proposed` test that varies a creative element. Cite exact timestamp/image detail/copied line from `ad_copies`/`creative_inspections` in `reference`; when a strong later video element sits behind a weak opening, recommend moving it to the opening with timestamp. Use `ad_variant_id=null` only for a wholly new creative. Else `[]`.
5. `comparisons`: each entry requires `status, comparison_id, arms, varied, held_fixed`.
   - `analyzed`: for relevant completed packet comparisons, use recorded `comparison_id` and EXACT `arm_id` strings in `arms` (no variant embellishments); report BOTH arms' primary & secondary vs limit in `finding`; copy control/treatment labels strictly from packet text or omit if ambiguous. ALWAYS cite `comparison_caveats` (e.g., `non_randomized_assignment`, `incomplete_as_of`, `missing_held_fixed`) and `assignment_method` limitations when present.
   - `proposed`: when `question` asks for a test or more evidence could change the decision, set `comparison_id=null`, short arm names, `varied`, `held_fixed`, and `decision_rule` with primary/secondary thresholds. If test prices are given, include `estimated_cost_usd` (both arms + fees), `available_for_test_usd` (remaining budget after rollout), `fits_budget`, and per-arm affordability/shortfall if asked; set `fits_deadline` ONLY if a result deadline is given. Include any requested engagement metric (with window bounds) from segment/inspection data if asked, or note unavailable. Else `[]`.
6. `evidence_refs`: cite ONLY `source_id`s from `allowed_evidence_source_ids` with specific claims (include `case_id`/limit and report IDs behind funded pairs).
7. `rationale`: cover client goal, primary ranking, secondary check, caps/unallocated budget, pending items, and EVERY intermediate figure requested in `question` (combined totals, per-arm affordability/shortfall, sensitivity, install/attention leaders, travel/hard-stop decisions, expansion headroom). Use `greedy_allocation_suggestion.funded_totals` and `headroom` verbatim when not deviating. For travel/hard-stop questions: copy naming the target market can travel (flag image defects without blocking greedy); hard stop = 0 applicable ad cap or copy naming a different market. Phrase pending exclusions as: "not funded today because its guardrail is unconfirmed at the cutoff".
8. Objective semantics: minimize `cost_per_outcome`; maximize `max_confirmed_outcomes` and `net_value`. Respect `secondary_operator` (`<=` or `>=`).
Return ONLY JSON matching the schema (no `decision_metrics` field).
"""

_PLANNER_SCHEMA_HINT = (
    "Output JSON schema: {allocations:[{ad_variant_id,scope_id,allocation_usd}], "
    "creative_recommendations:[{ad_variant_id|null,element,proposed_change,reference?,reason?,source_id?}], "
    "comparisons:[{status:analyzed|proposed,comparison_id,arms:[strings],varied:[strings],held_fixed:[strings],"
    "finding?|decision_rule?,estimated_cost_usd?,available_for_test_usd?,fits_budget?,fits_deadline?}], "
    "evidence_refs:[{source_id,detail}], rationale:string}"
)


def _assemble_plan(
    planner_out: dict[str, Any],
    case_id: str,
    request: dict[str, Any],
    metrics_result: dict[str, Any],
) -> dict[str, Any]:
    allocations = []
    total = Decimal("0")
    for entry in planner_out.get("allocations") or []:
        if not isinstance(entry, dict):
            allocations.append(entry)  # let the validator report it
            continue
        amount = entry.get("allocation_usd")
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        try:
            total += Decimal(str(amount))
        except Exception:
            pass
        allocations.append(
            {
                "ad_variant_id": entry.get("ad_variant_id"),
                "scope": {"scope_id": entry.get("scope_id")},
                "allocation_usd": amount,
            }
        )
    budget = Decimal(str(request["budget_usd"]))
    unallocated = budget - total
    unallocated_value: Any = int(unallocated) if unallocated == unallocated.to_integral_value() else float(unallocated)

    decision_metrics = []
    for m in metrics_result["metrics"]:
        sec = {
            "name": m["secondary"]["name"],
            "value": m["secondary"]["value"],
            "unit": m["secondary"]["unit"],
            "status": m["secondary"]["status"],
            "operator": m["secondary"]["operator"],
            "limit": m["secondary"]["limit"],
            "meets_limit": m["secondary"]["meets_limit"],
        }
        if m["secondary"].get("numerator") is not None:
            sec["numerator"] = m["secondary"]["numerator"]
            sec["denominator"] = m["secondary"]["denominator"]
        dm_entry: dict[str, Any] = {
            "ad_variant_id": m["ad_variant_id"],
            "scope": {"scope_id": m["scope"]["scope_id"]},
            "spend_usd": m["spend_usd"],
            "primary": dict(m["primary"]),
            "secondary": sec,
        }
        if m["qualifying_outcomes"] is not None:
            dm_entry["qualifying_outcomes"] = m["qualifying_outcomes"]
        decision_metrics.append(dm_entry)

    return {
        "case_id": case_id,
        "allocations_json": allocations,
        "unallocated_budget_usd": unallocated_value,
        "decision_metrics_json": decision_metrics,
        "creative_recommendations_json": planner_out.get("creative_recommendations") or [],
        "comparisons_json": planner_out.get("comparisons") or [],
        "evidence_refs_json": planner_out.get("evidence_refs") or [],
        "rationale": planner_out.get("rationale") or "",
    }


def run_case(
    case_id: str,
    llm_client: LLMClient,
    *,
    traces_dir: Path | None = None,
    cache_dir: Path | None = None,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Run one case end-to-end; returns {case_id, plan, trace, valid}."""
    started = datetime.now(timezone.utc).isoformat()
    trace: dict[str, Any] = {
        "case_id": case_id,
        "started_at": started,
        "backend": llm_client.backend,
        "prompt_version": PROMPT_VERSION,
        "model": llm_client.model_for(False) or (f"{llm_client.backend}-config-default" if llm_client.backend == "codex-cli" else ""),
        "vlm_model": llm_client.model_for(True),
        "tool_calls": [],
        "creative_inspection_trigger": None,
        "llm_calls": [],
        "validation_attempts": [],
        "status": "running",
    }
    tool_calls: list[dict[str, Any]] = trace["tool_calls"]
    request = _tool_call(trace, "get_request", {"case_id": case_id}, lambda: _request_row(case_id))
    as_of = request["as_of"]
    brief = _tool_call(trace, "get_campaign_brief", {"campaign_id": request["campaign_id"]},
                       lambda: get_campaign_brief(request["campaign_id"]))
    scopes_result = _tool_call(trace, "get_eligible_scopes_and_limits", {"case_id": case_id},
                               lambda: get_eligible_scopes_and_limits(case_id))
    metrics_result = _tool_call(trace, "get_performance_metrics", {"case_id": case_id, "as_of": as_of},
                                lambda: get_performance_metrics(case_id, as_of))
    ab_result = _tool_call(trace, "get_ab_tests", {"case_id": case_id, "as_of": as_of},
                           lambda: get_ab_tests(case_id, as_of))
    creatives_result = _tool_call(trace, "get_ad_creatives", {"case_id": case_id},
                                  lambda: get_ad_creatives(case_id))
    greedy_suggestion = _tool_call(
        trace, "greedy_allocation_suggestion", {"case_id": case_id, "as_of": as_of},
        lambda: greedy_allocation_suggestion(case_id, as_of),
    )

    triggered, reason, ad_ids = needs_creative_inspection(
        request, metrics_result["metrics"], ab_result["comparisons"], creatives_result["creatives"],
        as_of=as_of,
    )
    trace["creative_inspection_trigger"] = {
        "triggered": triggered,
        "reason": reason or None,
        "ad_ids": ad_ids,
    }
    inspections: list[dict[str, Any]] = []
    if triggered:
        insp = _tool_call(
            trace,
            "inspect_creatives_for_case",
            {"case_id": case_id, "ad_ids": ad_ids, "reason": reason},
            lambda: inspect_creatives_for_case(
                case_id, ad_ids, reason, llm_client,
                cache_dir=cache_dir, case_creatives=creatives_result["creatives"],
                as_of=as_of,
            ),
        )
        inspections = insp["inspections"]
        trace["creative_inspection_trigger"]["cache_hits"] = insp["cache_hits"]
        trace["creative_inspection_trigger"]["llm_calls"] = insp["llm_calls"]
        for record in inspections:
            if record.get("llm_call"):
                trace["llm_calls"].append(
                    {
                        "purpose": f"creative_inspection:{record.get('ad_id')}",
                        "model": record.get("model"),
                        "backend": record.get("backend"),
                        "cache_hit": False,
                        **record["llm_call"],
                    }
                )

    packet = _build_packet(
        request, brief, scopes_result, metrics_result, ab_result, inspections,
        case_creatives=creatives_result["creatives"],
        greedy_suggestion=greedy_suggestion,
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "Evidence packet (JSON):\n"
                + json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
                + "\n\n"
                + _PLANNER_SCHEMA_HINT
                + "\nReturn ONLY the JSON object."
            ),
        },
    ]

    plan: dict[str, Any] | None = None
    validation: dict[str, Any] = {"valid": False, "errors": ["not attempted"], "warnings": []}
    planner_out: Any = None
    last_errors: list[str] = []
    for attempt in range(max_retries + 1):
        if attempt > 0:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Your previous plan failed validation. Fix ALL of these errors and return the "
                        "complete corrected JSON object (same schema, no other fields):\n"
                        + json.dumps(last_errors, ensure_ascii=False)
                        + "\nPrevious output:\n"
                        + json.dumps(planner_out, ensure_ascii=False)[:4000]
                    ),
                }
            )
        try:
            planner_out, result = llm_client.chat_json(messages, model=llm_client.model_for(False))
            trace["llm_calls"].append(
                {
                    "purpose": f"planner_attempt_{attempt}",
                    "model": result.model,
                    "backend": result.backend,
                    "usage": result.usage,
                    "latency_s": round(result.latency_s, 3),
                }
            )
        except LLMError as exc:
            trace["llm_calls"].append(
                {"purpose": f"planner_attempt_{attempt}", "error": str(exc)[:500]}
            )
            last_errors = [f"LLM call failed: {exc}"]
            planner_out = None
            trace["validation_attempts"].append({"attempt": attempt, "errors": last_errors})
            if attempt == max_retries:
                raise
            # Back off before retrying: provider free-tier limits are often
            # rolling per-minute windows, and immediate retries only deepen them.
            time.sleep(20 * (attempt + 1) + 10)
            continue
        if not isinstance(planner_out, dict):
            last_errors = [f"planner output is not a JSON object: {type(planner_out).__name__}"]
            trace["validation_attempts"].append({"attempt": attempt, "errors": last_errors})
            continue
        plan = _assemble_plan(planner_out, case_id, request, metrics_result)
        validation = validate_plan(case_id, plan)
        trace["validation_attempts"].append(
            {"attempt": attempt, "valid": validation["valid"], "errors": validation["errors"],
             "warnings": validation["warnings"]}
        )
        if validation["valid"]:
            break
        last_errors = validation["errors"]

    assert plan is not None
    trace["final_validation"] = {
        "valid": validation["valid"],
        "errors": validation["errors"],
        "warnings": validation["warnings"],
        "checks": validation.get("checks", {}),
    }
    trace["retries"] = len(trace["validation_attempts"]) - 1
    trace["planner_output"] = planner_out
    trace["final_plan"] = plan
    trace["status"] = "complete" if validation["valid"] else "complete_invalid_plan"
    trace["finished_at"] = datetime.now(timezone.utc).isoformat()
    trace["total_latency_s"] = round(
        sum(c.get("latency_s") or 0 for c in trace["llm_calls"]), 3
    )
    usage_totals = {"input_tokens": 0, "output_tokens": 0}
    for call in trace["llm_calls"]:
        usage = call.get("usage") or {}
        for key in usage_totals:
            if isinstance(usage.get(key), (int, float)):
                usage_totals[key] += int(usage[key])
    trace["token_totals"] = usage_totals

    if traces_dir is not None:
        traces_dir.mkdir(parents=True, exist_ok=True)
        tmp = traces_dir / f"{case_id}.json.tmp"
        tmp.write_text(json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(traces_dir / f"{case_id}.json")

    return {"case_id": case_id, "plan": plan, "trace": trace, "valid": validation["valid"]}


def _request_row(case_id: str) -> dict[str, Any]:
    from tools._db import get_request

    return get_request(case_id)
