"""Phase 2 verification for the deterministic tool layer.

Runs against all 37 sample cases: computed decision_metrics must match
dataset/sample_output.csv exactly (core fields), and every ground-truth
plan must pass validate_plan. Also covers strict-as_of null-vs-0 windows
and validator rejection cases. Runnable directly:
    python3 code/tests/test_tools.py
(or under pytest/unittest discovery.)
"""

import copy
import csv
import json
import sys
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

from tools import (  # noqa: E402
    configure_dataset,
    get_ab_tests,
    get_ad_creatives,
    get_applicable_ad_limit,
    get_campaign_brief,
    get_eligible_scopes_and_limits,
    get_performance_metrics,
    greedy_allocation_suggestion,
    validate_plan,
)
from tools.performance import _signed_terms_from_question  # noqa: E402


def _load_csv(name):
    with (REPO_ROOT / "dataset" / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


SAMPLE_REQUESTS = {r["case_id"]: r for r in _load_csv("sample_marketing_requests.csv")}
SAMPLE_OUTPUT = {r["case_id"]: r for r in _load_csv("sample_output.csv")}


def ground_truth_plan(case_id):
    row = SAMPLE_OUTPUT[case_id]
    plan = {}
    for key, raw in row.items():
        plan[key] = json.loads(raw) if key.endswith("_json") else raw
    plan["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
    return plan


def computed_map(case_id, as_of=None):
    req = SAMPLE_REQUESTS[case_id]
    result = get_performance_metrics(case_id, as_of or req["as_of"])
    return result, {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in result["metrics"]}


class TestBriefs(unittest.TestCase):
    def test_all_sample_briefs_load(self):
        for case_id, req in SAMPLE_REQUESTS.items():
            brief = get_campaign_brief(req["campaign_id"])
            self.assertEqual(brief["campaign_id"], req["campaign_id"], case_id)
            self.assertIn("Success criteria", brief["sections"], case_id)
            self.assertIn("Budget", brief["sections"], case_id)
            self.assertTrue(brief["primary_metric_text"], case_id)

    def test_unknown_campaign_raises(self):
        with self.assertRaises(KeyError):
            get_campaign_brief("campaign_999")


class TestScopes(unittest.TestCase):
    def test_case02_eligible_vs_traps(self):
        result = get_eligible_scopes_and_limits("case_02")
        self.assertEqual({s["scope_id"] for s in result["scopes"]}, {"scope_40", "scope_54"})
        self.assertEqual({s["scope_id"] for s in result["ineligible_scopes"]}, {"scope_35", "scope_64"})

    def test_ad_limit_cutoff(self):
        row = get_applicable_ad_limit("scope_110", "ad_12", "2026-06-05")
        self.assertIsNotNone(row)
        self.assertEqual(row["limit_id"], "ad-limit_01")
        self.assertEqual(row["max_spend_usd"], 55.0)
        # Effective/reported 2026-06-05: invisible the day before.
        self.assertIsNone(get_applicable_ad_limit("scope_110", "ad_12", "2026-06-04"))

    def test_dm_scopes_equal_eligible_scopes_for_all_samples(self):
        for case_id in SAMPLE_REQUESTS:
            result = get_eligible_scopes_and_limits(case_id)
            eligible = {s["scope_id"] for s in result["scopes"]}
            dm = json.loads(SAMPLE_OUTPUT[case_id]["decision_metrics_json"])
            self.assertEqual({m["scope"]["scope_id"] for m in dm}, eligible, case_id)


class TestPerformanceMetrics(unittest.TestCase):
    def test_metrics_match_sample_output_all_37(self):
        total_pending = 0
        total_entries = 0
        for case_id, req in SAMPLE_REQUESTS.items():
            result, cmap = computed_map(case_id)
            sample_dm = json.loads(SAMPLE_OUTPUT[case_id]["decision_metrics_json"])
            smap = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in sample_dm}
            self.assertEqual(set(cmap), set(smap), f"{case_id} pair set")
            total_entries += len(smap)
            for pair, sample in smap.items():
                comp = cmap[pair]
                for part in ("primary", "secondary"):
                    for field in ("name", "value", "unit", "status"):
                        self.assertEqual(
                            comp[part][field], sample[part][field],
                            f"{case_id} {pair} {part}.{field}",
                        )
                self.assertEqual(comp["secondary"]["operator"], sample["secondary"]["operator"], case_id)
                self.assertEqual(comp["secondary"]["limit"], sample["secondary"]["limit"], case_id)
                self.assertEqual(comp["secondary"]["meets_limit"], sample["secondary"]["meets_limit"], case_id)
                if sample["secondary"]["status"] == "pending":
                    total_pending += 1
                    self.assertIsNone(comp["secondary"]["value"], f"{case_id} {pair} pending must be None")
                    self.assertIsNone(comp["secondary"]["numerator"], f"{case_id} {pair} pending numerator")
                if "spend_usd" in sample:
                    self.assertEqual(comp["spend_usd"], sample["spend_usd"], f"{case_id} {pair} spend")
                if "qualifying_outcomes" in sample:
                    self.assertEqual(
                        comp["qualifying_outcomes"], sample["qualifying_outcomes"],
                        f"{case_id} {pair} qualifying",
                    )
                if "numerator" in sample["secondary"]:
                    self.assertEqual(comp["secondary"]["numerator"], sample["secondary"]["numerator"], case_id)
                    self.assertEqual(comp["secondary"]["denominator"], sample["secondary"]["denominator"], case_id)
            # Strict cutoff: nothing dated after as_of leaks into details.
            for entry in result["metrics"]:
                for det in entry["delivery_details"]:
                    self.assertLessEqual(det["delivery_date"], req["as_of"], case_id)
                    for key in ("outcome", "secondary"):
                        reported = det[key]["reported_on"]
                        if reported is not None:
                            self.assertLessEqual(reported, req["as_of"], case_id)
        self.assertEqual(total_entries, 270)
        self.assertEqual(total_pending, 64)

    def test_case01_omitted_spend_and_counts_still_compute(self):
        # sample_output case_01 omits spend_usd/qualifying_outcomes (optional
        # in SPEC §2.2); the tool must still compute them exactly.
        _, cmap = computed_map("case_01")
        self.assertEqual(cmap[("ad_13", "scope_110")]["qualifying_outcomes"], 12)
        self.assertEqual(cmap[("ad_13", "scope_110")]["spend_usd"], 72.0)
        self.assertEqual(cmap[("ad_12", "scope_29")]["qualifying_outcomes"], 9)
        self.assertEqual(cmap[("ad_12", "scope_29")]["spend_usd"], 90.0)

    def test_pending_window_transitions_to_confirmed_zero(self):
        _, at_cutoff = computed_map("case_01", "2026-06-05")
        pending = at_cutoff[("ad_12", "scope_29")]["secondary"]
        self.assertEqual(pending["status"], "pending")
        self.assertIsNone(pending["value"])  # never 0 while unclosed
        _, after = computed_map("case_01", "2026-06-08")
        settled = after[("ad_12", "scope_29")]["secondary"]
        self.assertEqual(settled["status"], "confirmed")
        self.assertEqual(settled["value"], 0.0)  # measured zero, numeric
        self.assertIsNotNone(settled["value"])
        self.assertEqual(settled["numerator"], 0)
        self.assertEqual(settled["denominator"], 28)

    def test_case13_pending_then_settles(self):
        _, before = computed_map("case_13", "2026-01-19")
        self.assertEqual(before[("ad_56", "scope_105")]["secondary"]["status"], "pending")
        self.assertIsNone(before[("ad_56", "scope_105")]["secondary"]["value"])
        _, on = computed_map("case_13", "2026-01-20")
        sec = on[("ad_56", "scope_105")]["secondary"]
        self.assertEqual(sec["status"], "confirmed")
        self.assertEqual(sec["value"], 33.33)

    def test_net_value_formula(self):
        _, cmap = computed_map("case_12")
        for entry in cmap.values():
            if entry["primary"]["name"] == "net_value":
                expected = entry["qualifying_outcomes"] * 26.0 - entry["spend_usd"]
                self.assertEqual(entry["primary"]["value"], expected)

    def test_signed_terms_parser(self):
        question = (
            "Calculate value using the signed contribution terms published and "
            "effective on 2026-12-15 are $22 per qualifying unit for ad_09 and "
            "$25 for ad_11. These amounts already reflect returns."
        )
        self.assertEqual(
            _signed_terms_from_question(question, "2026-12-16"),
            {"ad_09": 22.0, "ad_11": 25.0},
        )
        self.assertEqual(_signed_terms_from_question(question, "2026-12-14"), {})

    def test_confirmed_zero_secondary_is_not_null(self):
        _, cmap = computed_map("case_24")
        sec = cmap[("ad_107", "scope_38")]["secondary"]
        self.assertEqual(sec["value"], 0.0)
        self.assertTrue(sec["meets_limit"])


class TestAbTests(unittest.TestCase):
    def test_tool_matches_sample_analyzed_for_all_37(self):
        for case_id, req in SAMPLE_REQUESTS.items():
            result = get_ab_tests(case_id, req["as_of"])
            tool_ids = {c["comparison_id"] for c in result["comparisons"] if c["complete_as_of"]}
            sample = json.loads(SAMPLE_OUTPUT[case_id]["comparisons_json"])
            sample_ids = {c["comparison_id"] for c in sample if c["status"] == "analyzed"}
            self.assertEqual(tool_ids, sample_ids, case_id)
            for comp in result["comparisons"]:
                self.assertTrue(comp["complete_as_of"], case_id)
                self.assertGreaterEqual(len(comp["arms"]), 2, case_id)

    def test_case01_arms(self):
        result = get_ab_tests("case_01", "2026-06-05")
        [comp] = result["comparisons"]
        self.assertEqual(comp["comparison_id"], "ab-test_01")
        self.assertEqual({a["delivery_id"] for a in comp["arms"]}, {"delivery_01", "delivery_02"})


class TestCreatives(unittest.TestCase):
    def test_sample_creative_ads_are_returned(self):
        for case_id in SAMPLE_REQUESTS:
            result = get_ad_creatives(case_id)
            returned = {c["ad_variant_id"] for c in result["creatives"]}
            sample = json.loads(SAMPLE_OUTPUT[case_id]["creative_recommendations_json"])
            for rec in sample:
                if rec["ad_variant_id"] is not None:
                    self.assertIn(rec["ad_variant_id"], returned, case_id)

    def test_carousel_media_paths_split_and_resolved(self):
        # ad_33 (delivered in case_08) carries 8 newline-separated jpg paths.
        result = get_ad_creatives("case_08")
        ad33 = next(c for c in result["creatives"] if c["ad_variant_id"] == "ad_33")
        self.assertEqual(len(ad33["media_paths"]), 8)
        self.assertTrue(all(f["exists"] for f in ad33["media_files"]))
        self.assertTrue(ad33["media_exists"])
        self.assertEqual(ad33["media_type"], "image")

    def test_case01_video_and_segments(self):
        result = get_ad_creatives("case_01")
        ad13 = next(c for c in result["creatives"] if c["ad_variant_id"] == "ad_13")
        self.assertEqual(ad13["media_type"], "video")
        self.assertTrue(ad13["media_exists"])
        self.assertTrue(ad13["delivered_in_case_scopes"])
        starts = {s["segment_start_ms"] for s in ad13["video_segments"]}
        self.assertIn(0, starts)
        self.assertIn(3000, starts)


class TestValidatePlan(unittest.TestCase):
    def test_all_37_ground_truth_plans_pass(self):
        for case_id in SAMPLE_REQUESTS:
            result = validate_plan(case_id, ground_truth_plan(case_id))
            self.assertTrue(result["valid"], f"{case_id}: {result['errors']}")

    def test_string_cells_accepted(self):
        row = SAMPLE_OUTPUT["case_01"]
        plan = dict(row)
        plan["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
        self.assertTrue(validate_plan("case_01", plan)["valid"])

    def test_rejects_budget_mismatch(self):
        plan = ground_truth_plan("case_01")
        plan["unallocated_budget_usd"] += 1
        result = validate_plan("case_01", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("BUDGET_MISMATCH") for e in result["errors"]))

    def test_rejects_ineligible_scope(self):
        plan = ground_truth_plan("case_02")
        plan["allocations_json"] = [
            {"ad_variant_id": "ad_04", "scope": {"scope_id": "scope_35"}, "allocation_usd": 77}
        ]
        plan["unallocated_budget_usd"] = 94.0
        result = validate_plan("case_02", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("ELIGIBILITY") for e in result["errors"]))

    def test_rejects_scope_cap(self):
        plan = ground_truth_plan("case_02")
        plan["allocations_json"] = [
            {"ad_variant_id": "ad_04", "scope": {"scope_id": "scope_40"}, "allocation_usd": 78}
        ]
        plan["unallocated_budget_usd"] = 93.0
        result = validate_plan("case_02", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("SCOPE_CAP") for e in result["errors"]), result["errors"])

    def test_rejects_ad_cap(self):
        plan = copy.deepcopy(ground_truth_plan("case_01"))
        plan["allocations_json"][0]["allocation_usd"] = 56  # ad-limit_01 cap is 55
        plan["unallocated_budget_usd"] = 14.0
        result = validate_plan("case_01", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("AD_CAP:") for e in result["errors"]), result["errors"])

    def test_rejects_confirmed_guardrail_failure(self):
        plan = ground_truth_plan("case_01")
        plan["allocations_json"] = [
            {"ad_variant_id": "ad_13", "scope": {"scope_id": "scope_110"}, "allocation_usd": 70}
        ]
        plan["unallocated_budget_usd"] = 110.0
        result = validate_plan("case_01", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("GUARDRAIL_FAIL") for e in result["errors"]))

    def test_rejects_pending_guardrail_by_default_allows_when_explicit(self):
        plan = ground_truth_plan("case_02")
        plan["allocations_json"] = [
            {"ad_variant_id": "ad_02", "scope": {"scope_id": "scope_40"}, "allocation_usd": 77}
        ]
        plan["unallocated_budget_usd"] = 94.0
        strict = validate_plan("case_02", plan)
        self.assertFalse(strict["valid"])
        self.assertTrue(any(e.startswith("GUARDRAIL_PENDING") for e in strict["errors"]))
        relaxed = validate_plan("case_02", plan, allow_pending_guardrail=True)
        self.assertTrue(relaxed["valid"], relaxed["errors"])
        self.assertTrue(any("GUARDRAIL_PENDING" in w for w in relaxed["warnings"]))

    def test_rejects_tampered_decision_metric(self):
        plan = copy.deepcopy(ground_truth_plan("case_01"))
        plan["decision_metrics_json"][0]["primary"]["value"] += 1
        result = validate_plan("case_01", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("METRIC_MISMATCH") for e in result["errors"]))

    def test_rejects_schema_violations(self):
        plan = copy.deepcopy(ground_truth_plan("case_01"))
        plan["allocations_json"][0]["scope"] = {"scope_id": "scope_110", "extra": 1}
        result = validate_plan("case_01", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("SCHEMA") for e in result["errors"]))

    def test_rejects_proposed_creative_test_without_creative_entry(self):
        plan = copy.deepcopy(ground_truth_plan("case_636"))
        plan["creative_recommendations_json"] = []
        result = validate_plan("case_636", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(
            any(e.startswith("CREATIVE_MISSING_FOR_PROPOSED_TEST") for e in result["errors"]),
            result["errors"],
        )

    def test_rejects_unknown_evidence_source(self):
        plan = copy.deepcopy(ground_truth_plan("case_02"))
        plan["evidence_refs_json"].append({"source_id": "outcome-report_06", "detail": "hallucinated id from another case"})
        result = validate_plan("case_02", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("EVIDENCE_UNKNOWN_SOURCE") for e in result["errors"]), result["errors"])

    def test_rejects_cross_case_client_delivery_keeps_peer_delivery(self):
        # case_33 ground truth cites peer delivery_736 (scope_273, case_id NULL) -> passes.
        self.assertTrue(validate_plan("case_33", ground_truth_plan("case_33"))["valid"])
        # Citing another client case's delivery (delivery_01 belongs to case_01) fails for case_02.
        plan = copy.deepcopy(ground_truth_plan("case_02"))
        plan["evidence_refs_json"].append({"source_id": "delivery_01", "detail": "misattributed client delivery"})
        result = validate_plan("case_02", plan)
        self.assertFalse(result["valid"])
        self.assertTrue(any(e.startswith("EVIDENCE_UNKNOWN_SOURCE") for e in result["errors"]), result["errors"])

    def test_malformed_plan_returns_invalid_not_raise(self):
        result = validate_plan("case_01", "{not json")
        self.assertFalse(result["valid"])
        result = validate_plan("case_999", {})
        self.assertFalse(result["valid"])


def _build_synthetic_dataset(root: Path, *, req_rows: list[dict], ads: list[dict], scopes: list[dict],
                             deliveries: list[dict], outcomes: list[dict], secondaries: list[dict],
                             limits: list[dict] = (), ab_rows: list[dict] = ()) -> Path:
    import sqlite3

    def _mk(db_name: str, ddl: str, insert_sql: str, rows: list[tuple]) -> None:
        conn = sqlite3.connect(root / db_name)
        conn.execute(ddl)
        if rows:
            conn.executemany(insert_sql, rows)
        conn.commit()
        conn.close()

    _mk("ads.sqlite",
        "CREATE TABLE ads (ad_id TEXT PRIMARY KEY, campaign_id TEXT, ad_copy TEXT, cta TEXT, media_path TEXT, ad_source TEXT, brand TEXT)",
        "INSERT INTO ads VALUES (?,?,?,?,?,?,?)",
        [(a["ad_id"], a["campaign_id"], a.get("ad_copy", "buy"), a.get("cta", "Go"), "", a.get("ad_source", "campaign"), "TestBrand") for a in ads])
    _mk("case_scopes.sqlite",
        "CREATE TABLE case_scopes (scope_id TEXT PRIMARY KEY, case_id TEXT, country TEXT, region TEXT, audience TEXT, platform TEXT, channel TEXT, device TEXT, os TEXT, language TEXT, age_band TEXT, eligible INTEGER, max_spend_usd REAL)",
        "INSERT INTO case_scopes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(s["scope_id"], s["case_id"], "US", "NYC", "all", "Meta", "feed", "mobile", "iOS", "en-US", "18+", s.get("eligible", 1), s.get("max_spend_usd")) for s in scopes])
    _mk("delivery_report.sqlite",
        "CREATE TABLE delivery_report (delivery_id TEXT PRIMARY KEY, scope_id TEXT, delivery_date TEXT, impressions INTEGER, clicks INTEGER, interactions INTEGER, video_starts INTEGER, spend_usd REAL, ad_id TEXT)",
        "INSERT INTO delivery_report VALUES (?,?,?,?,?,?,?,?,?)",
        [(d["delivery_id"], d["scope_id"], d.get("delivery_date", "2026-05-01"), 1000, 50, 50, 0, d["spend_usd"], d["ad_id"]) for d in deliveries])
    _mk("outcome_reports.sqlite",
        "CREATE TABLE outcome_reports (report_id TEXT PRIMARY KEY, delivery_id TEXT, event TEXT, stage TEXT, count INTEGER, reported_on TEXT, settles_on TEXT, measurement_definition TEXT)",
        "INSERT INTO outcome_reports VALUES (?,?,?,?,?,?,?,?)",
        [(o["report_id"], o["delivery_id"], o["event"], "outcome", o["count"], o.get("reported_on", "2026-05-02"), None, None) for o in outcomes])
    _mk("secondary_reports.sqlite",
        "CREATE TABLE secondary_reports (report_id TEXT PRIMARY KEY, delivery_id TEXT, metric TEXT, numerator INTEGER, denominator INTEGER, window_days INTEGER, reported_on TEXT, settles_on TEXT)",
        "INSERT INTO secondary_reports VALUES (?,?,?,?,?,?,?,?)",
        [(r["report_id"], r["delivery_id"], r["metric"], r["numerator"], r["denominator"], 7, r.get("reported_on", "2026-05-02"), None) for r in secondaries])
    _mk("ad_limits.sqlite",
        "CREATE TABLE ad_limits (limit_id TEXT PRIMARY KEY, scope_id TEXT, ad_id TEXT, max_spend_usd REAL, remaining_capacity INTEGER, effective_on TEXT, reported_on TEXT, reason TEXT)",
        "INSERT INTO ad_limits VALUES (?,?,?,?,?,?,?,?)",
        [(l["limit_id"], l["scope_id"], l["ad_id"], l.get("max_spend_usd"), l.get("remaining_capacity"), l.get("effective_on", "2026-05-01"), l.get("reported_on", "2026-05-01"), "limit") for l in limits])
    _mk("ab_tests.sqlite",
        "CREATE TABLE ab_tests (comparison_id TEXT, arm_id TEXT, delivery_id TEXT, assignment_method TEXT, changed_element TEXT, held_fixed TEXT, reported_on TEXT, PRIMARY KEY (comparison_id, arm_id, delivery_id))",
        "INSERT INTO ab_tests VALUES (?,?,?,?,?,?,?)",
        [(a["comparison_id"], a["arm_id"], a["delivery_id"], a["assignment_method"], a.get("changed_element", "copy"), a.get("held_fixed", ""), a.get("reported_on", "2026-05-02")) for a in ab_rows])
    _mk("video_segment_metrics.sqlite",
        "CREATE TABLE video_segment_metrics (segment_report_id TEXT PRIMARY KEY, delivery_id TEXT, segment_start_ms INTEGER, segment_end_ms INTEGER, playbacks_at_start INTEGER, playbacks_at_end INTEGER, cta_clicks INTEGER, reported_on TEXT)",
        "INSERT INTO video_segment_metrics VALUES (?,?,?,?,?,?,?,?)",
        [])

    cols = ["case_id", "campaign_id", "question", "as_of", "decision_deadline", "budget_usd",
            "objective", "success_event", "outcome_value_usd", "incentive_cost_usd",
            "secondary_metric", "secondary_operator", "secondary_limit_pct"]
    csv_path = root / "private_requests.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for row in req_rows:
            w.writerow({c: row.get(c, "") for c in cols})
    return csv_path


class TestDynamicAndHardening(unittest.TestCase):
    def test_configure_dataset_loads_custom_csv(self):
        import tempfile
        from tools._db import get_request

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "custom_requests.csv"
            p.write_text(
                "case_id,campaign_id,question,as_of,decision_deadline,budget_usd,objective,success_event,outcome_value_usd,incentive_cost_usd,secondary_metric,secondary_operator,secondary_limit_pct\n"
                "case_priv_999,campaign_03,Test?,2026-06-05,2026-06-07,99,cost_per_outcome,first_order,,,uninstall_rate,<=,10\n",
                encoding="utf-8",
            )
            try:
                configure_dataset(requests_csv=p)
                req = get_request("case_priv_999")
                self.assertEqual(req["budget_usd"], "99")
            finally:
                configure_dataset()

    def test_allocator_enforces_remaining_capacity_zero_and_positive(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = _build_synthetic_dataset(
                root,
                req_rows=[
                    {"case_id": "priv_1", "campaign_id": "camp_1", "question": "Q", "as_of": "2026-05-05",
                     "decision_deadline": "2026-05-07", "budget_usd": "100", "objective": "cost_per_outcome",
                     "success_event": "order", "secondary_metric": "ret", "secondary_operator": "<=", "secondary_limit_pct": "10"},
                ],
                ads=[{"ad_id": "ad_a", "campaign_id": "camp_1"}, {"ad_id": "ad_b", "campaign_id": "camp_1"}],
                scopes=[{"scope_id": "sc_1", "case_id": "priv_1", "max_spend_usd": 100.0}],
                deliveries=[
                    {"delivery_id": "del_a", "scope_id": "sc_1", "spend_usd": 100.0, "ad_id": "ad_a"},
                    {"delivery_id": "del_b", "scope_id": "sc_1", "spend_usd": 100.0, "ad_id": "ad_b"},
                ],
                outcomes=[
                    {"report_id": "or_1", "delivery_id": "del_a", "event": "order", "count": 5},
                    {"report_id": "or_2", "delivery_id": "del_b", "event": "order", "count": 3},
                ],
                secondaries=[
                    {"report_id": "sr_1", "delivery_id": "del_a", "metric": "ret", "numerator": 1, "denominator": 50},
                    {"report_id": "sr_2", "delivery_id": "del_b", "metric": "ret", "numerator": 1, "denominator": 50},
                ],
                limits=[
                    {"limit_id": "lim_a", "scope_id": "sc_1", "ad_id": "ad_a", "max_spend_usd": 100.0, "remaining_capacity": 0},
                    {"limit_id": "lim_b", "scope_id": "sc_1", "ad_id": "ad_b", "max_spend_usd": 100.0, "remaining_capacity": 1},
                ],
            )
            try:
                configure_dataset(dataset_dir=root, requests_csv=csv_path)
                sugg = greedy_allocation_suggestion("priv_1")
                # ad_a has remaining_capacity=0 so skipped; ad_b capped at floor(1*100/3)=33.33
                self.assertEqual(len(sugg["allocations"]), 1)
                self.assertEqual(sugg["allocations"][0]["ad_variant_id"], "ad_b")
                self.assertEqual(sugg["allocations"][0]["allocation_usd"], 33.33)
                self.assertEqual(sugg["unallocated_budget_usd"], 66.67)
                # Ensure allocator's suggestion passes validate_plan without AD_CAPACITY errors.
                metrics = get_performance_metrics("priv_1", "2026-05-05")["metrics"]
                dm = [
                    {
                        "ad_variant_id": m["ad_variant_id"],
                        "scope": m["scope"],
                        "primary": m["primary"],
                        "secondary": {k: m["secondary"][k] for k in ("name", "value", "unit", "status", "operator", "limit", "meets_limit")},
                    }
                    for m in metrics
                ]
                plan = {
                    "case_id": "priv_1",
                    "allocations_json": sugg["allocations"],
                    "unallocated_budget_usd": sugg["unallocated_budget_usd"],
                    "decision_metrics_json": dm,
                    "creative_recommendations_json": [],
                    "comparisons_json": [],
                    "evidence_refs_json": [{"source_id": "priv_1", "detail": "budget"}],
                    "rationale": "ok",
                }
                val = validate_plan("priv_1", plan)
                self.assertTrue(val["valid"], val["errors"])
            finally:
                configure_dataset()

    def test_allocator_net_value_excludes_non_positive_and_tie_breaks_desc(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = _build_synthetic_dataset(
                root,
                req_rows=[
                    {"case_id": "priv_nv", "campaign_id": "camp_1", "question": "Q", "as_of": "2026-05-05",
                     "decision_deadline": "2026-05-07", "budget_usd": "30", "objective": "net_value",
                     "success_event": "order", "outcome_value_usd": "10", "secondary_metric": "ret",
                     "secondary_operator": "<=", "secondary_limit_pct": "10"},
                ],
                ads=[
                    {"ad_id": "ad_neg", "campaign_id": "camp_1"},
                    {"ad_id": "ad_small", "campaign_id": "camp_1"},
                    {"ad_id": "ad_big", "campaign_id": "camp_1"},
                ],
                scopes=[{"scope_id": "sc_1", "case_id": "priv_nv", "max_spend_usd": 30.0}],
                deliveries=[
                    {"delivery_id": "d_neg", "scope_id": "sc_1", "spend_usd": 50.0, "ad_id": "ad_neg"},
                    {"delivery_id": "d_small", "scope_id": "sc_1", "spend_usd": 10.0, "ad_id": "ad_small"},
                    {"delivery_id": "d_big", "scope_id": "sc_1", "spend_usd": 20.0, "ad_id": "ad_big"},
                ],
                outcomes=[
                    {"report_id": "or_neg", "delivery_id": "d_neg", "event": "order", "count": 2},   # net = 20-50 = -30
                    {"report_id": "or_small", "delivery_id": "d_small", "event": "order", "count": 3}, # net = 30-10 = 20 (ratio 2.0)
                    {"report_id": "or_big", "delivery_id": "d_big", "event": "order", "count": 6},     # net = 60-20 = 40 (ratio 2.0)
                ],
                secondaries=[
                    {"report_id": "sr_neg", "delivery_id": "d_neg", "metric": "ret", "numerator": 1, "denominator": 50},
                    {"report_id": "sr_small", "delivery_id": "d_small", "metric": "ret", "numerator": 1, "denominator": 50},
                    {"report_id": "sr_big", "delivery_id": "d_big", "metric": "ret", "numerator": 1, "denominator": 50},
                ],
            )
            try:
                configure_dataset(dataset_dir=root, requests_csv=csv_path)
                sugg = greedy_allocation_suggestion("priv_nv")
                ranked_ids = [r["ad_variant_id"] for r in sugg["ranking"]]
                self.assertNotIn("ad_neg", ranked_ids)
                # Equal ratio (2.0): ad_big (net 40) must rank before ad_small (net 20).
                self.assertEqual(ranked_ids, ["ad_big", "ad_small"])
                self.assertEqual(sugg["allocations"][0]["ad_variant_id"], "ad_big")
            finally:
                configure_dataset()

    def test_ab_tests_caveats_and_randomization(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = _build_synthetic_dataset(
                root,
                req_rows=[
                    {"case_id": "priv_ab", "campaign_id": "camp_1", "question": "Q", "as_of": "2026-05-05",
                     "decision_deadline": "2026-05-07", "budget_usd": "50", "objective": "cost_per_outcome",
                     "success_event": "order", "secondary_metric": "ret", "secondary_operator": "<=", "secondary_limit_pct": "10"},
                ],
                ads=[{"ad_id": "ad_1", "campaign_id": "camp_1"}, {"ad_id": "ad_2", "campaign_id": "camp_1"}],
                scopes=[{"scope_id": "sc_1", "case_id": "priv_ab", "max_spend_usd": 50.0}],
                deliveries=[
                    {"delivery_id": "d_1", "scope_id": "sc_1", "spend_usd": 20.0, "ad_id": "ad_1", "delivery_date": "2026-05-01"},
                    {"delivery_id": "d_2", "scope_id": "sc_1", "spend_usd": 20.0, "ad_id": "ad_2", "delivery_date": "2026-05-01"},
                    {"delivery_id": "d_3", "scope_id": "sc_1", "spend_usd": 20.0, "ad_id": "ad_2", "delivery_date": "2026-05-10"},
                ],
                outcomes=[],
                secondaries=[],
                ab_rows=[
                    {"comparison_id": "cmp_bad", "arm_id": "arm_a", "delivery_id": "d_1",
                     "assignment_method": "Manual geo_match without randomization", "held_fixed": "", "reported_on": "2026-05-02"},
                    {"comparison_id": "cmp_bad", "arm_id": "arm_b", "delivery_id": "d_3",
                     "assignment_method": "Manual geo_match without randomization", "held_fixed": "", "reported_on": "2026-05-12"},
                    {"comparison_id": "cmp_good", "arm_id": "arm_a", "delivery_id": "d_1",
                     "assignment_method": "Randomized 50/50 split", "held_fixed": "copy, audience", "reported_on": "2026-05-02"},
                    {"comparison_id": "cmp_good", "arm_id": "arm_b", "delivery_id": "d_2",
                     "assignment_method": "Randomized 50/50 split", "held_fixed": "copy, audience", "reported_on": "2026-05-02"},
                ],
            )
            try:
                configure_dataset(dataset_dir=root, requests_csv=csv_path)
                comps = {c["comparison_id"]: c for c in get_ab_tests("priv_ab", "2026-05-05")["comparisons"]}
                bad = comps["cmp_bad"]
                self.assertFalse(bad["is_randomized"])
                self.assertEqual(bad["excluded_arm_count"], 1)
                self.assertFalse(bad["complete_as_of"])
                self.assertEqual(set(bad["comparison_caveats"]), {"incomplete_as_of", "non_randomized_assignment", "missing_held_fixed"})
                good = comps["cmp_good"]
                self.assertTrue(good["is_randomized"])
                self.assertEqual(good["excluded_arm_count"], 0)
                self.assertTrue(good["complete_as_of"])
                self.assertEqual(good["comparison_caveats"], [])
            finally:
                configure_dataset()


if __name__ == "__main__":
    unittest.main(verbosity=2)
