"""Offline evaluator tests with a fake judge (no network).

Builds a synthetic trace for case_01 from real tool outputs + the worked
sample plan, then checks deterministic dims, leakage detection, missing
trace handling, and markdown rendering. Runnable: python3 code/tests/test_evaluator.py
"""

import copy
import csv
import sys
import tempfile
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

from evaluator import _parse_row, audit_case, render_evaluation, render_usage  # noqa: E402
from llm_client import LLMResult  # noqa: E402
from tools import (  # noqa: E402
    get_ab_tests,
    get_ad_creatives,
    get_campaign_brief,
    get_eligible_scopes_and_limits,
    get_performance_metrics,
    greedy_allocation_suggestion,
)


def _load(name):
    with (REPO_ROOT / "dataset" / name).open(newline="", encoding="utf-8") as fh:
        return {r["case_id"]: r for r in csv.DictReader(fh)}


REQUEST = _load("sample_marketing_requests.csv")["case_01"]
PLAN = _parse_row(_load("sample_output.csv")["case_01"])


class FakeJudge:
    backend = "fake"

    def model_for(self, vision=False):
        return "fake-judge"

    def chat_json(self, messages, model=None, max_tokens=None):
        result = LLMResult(
            text="{}", model="fake-judge", backend="fake",
            usage={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
            latency_s=0.01,
        )
        return {
            "rationale_score": 5,
            "creative_score": 5,
            "comparison_score": 5,
            "evidence_score": 5,
            "verdict": "pass",
            "findings": ["all claims grounded"],
        }, result


def _synthetic_trace():
    cid = "case_01"
    as_of = REQUEST["as_of"]
    calls = [
        ("get_campaign_brief", {"campaign_id": REQUEST["campaign_id"]}, get_campaign_brief(REQUEST["campaign_id"])),
        ("get_eligible_scopes_and_limits", {"case_id": cid}, get_eligible_scopes_and_limits(cid)),
        ("get_performance_metrics", {"case_id": cid, "as_of": as_of}, get_performance_metrics(cid, as_of)),
        ("get_ab_tests", {"case_id": cid, "as_of": as_of}, get_ab_tests(cid, as_of)),
        ("get_ad_creatives", {"case_id": cid}, get_ad_creatives(cid)),
        ("greedy_allocation_suggestion", {"case_id": cid, "as_of": as_of}, greedy_allocation_suggestion(cid, as_of)),
        (
            "inspect_creatives_for_case",
            {"case_id": cid, "ad_ids": ["ad_13", "ad_12"]},
            {
                "case_id": cid,
                "reason": "completed A/B comparison present",
                "inspections": [
                    {
                        "ad_id": "ad_13",
                        "cache_hit": False,
                        "video_segments": [
                            {"segment_report_id": "video-segment_01", "reported_on": "2026-05-28"},
                            {"segment_report_id": "video-segment_02", "reported_on": "2026-05-28"},
                        ],
                        "inspection": {"copy_summary": "test"},
                    },
                    {"ad_id": "ad_12", "cache_hit": False, "video_segments": [], "inspection": {"copy_summary": "test"}},
                ],
                "cache_hits": 0,
                "llm_calls": 2,
            },
        ),
    ]
    return {
        "case_id": cid,
        "backend": "fake",
        "model": "fake-model",
        "prompt_version": "planner-v3",
        "status": "complete",
        "retries": 0,
        "token_totals": {"input_tokens": 1000, "output_tokens": 200},
        "llm_calls": [
            {"purpose": "planner_attempt_0", "model": "fake-model", "backend": "fake",
             "usage": {"input_tokens": 1000, "output_tokens": 200}, "latency_s": 1.5}
        ],
        "tool_calls": [
            {"tool": name, "args": args, "latency_s": 0.01, "output": out}
            for name, args, out in calls
        ],
        "creative_inspection_trigger": {"triggered": True, "ad_ids": ["ad_13", "ad_12"], "cache_hits": 0, "llm_calls": 0},
        "final_plan": copy.deepcopy(PLAN),
        "final_validation": {"valid": True, "errors": [], "warnings": [], "checks": {}},
    }


class TestEvaluator(unittest.TestCase):
    def test_clean_case_passes_with_fake_judge(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = audit_case("case_01", REQUEST, copy.deepcopy(PLAN), _synthetic_trace(),
                               judge_client=FakeJudge(), judge_cache_dir=Path(tmp))
        self.assertEqual(audit["evidence_status"], "pass", audit["evidence"]["checks"])
        self.assertEqual(audit["decision_status"], "pass", audit["decision"]["checks"])
        self.assertEqual(audit["judge"]["rationale_score"], 5)
        self.assertIn(audit["overall"], ("pass", "warn"))  # warn only from heuristic rationale-number check

    def test_post_asof_leakage_detected(self):
        trace = _synthetic_trace()
        metrics_call = next(c for c in trace["tool_calls"] if c["tool"] == "get_performance_metrics")
        metrics_call["output"]["metrics"][0]["delivery_details"][0]["secondary"]["reported_on"] = "2999-01-01"
        audit = audit_case("case_01", REQUEST, copy.deepcopy(PLAN), trace, judge_client=None)
        self.assertEqual(audit["evidence_status"], "fail")
        self.assertTrue(any(c["code"] == "E_LEAKAGE" for c in audit["evidence"]["checks"]))

    def test_missing_trace_fails_all_dims(self):
        audit = audit_case("case_01", REQUEST, copy.deepcopy(PLAN), None)
        self.assertEqual(audit["overall"], "fail")

    def test_reports_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = audit_case("case_01", REQUEST, copy.deepcopy(PLAN), _synthetic_trace(),
                               judge_client=FakeJudge(), judge_cache_dir=Path(tmp))
        meta = {
            "generated_at": "2026-12-13T00:00:00+00:00",
            "requests_path": "dataset/sample_marketing_requests.csv",
            "output_path": "/tmp/out.csv",
            "traces_path": "code/traces",
            "n_requests": 1,
            "judge_mode": "all",
            "judge_backend": "fake",
            "judge_model": "fake-judge",
            "price_input_per_million": 0.0,
            "price_output_per_million": 0.0,
        }
        evaluation = render_evaluation([audit], meta)
        usage = render_usage([audit], meta)
        self.assertIn("case_01", evaluation)
        self.assertIn("Aggregate pass rates", evaluation)
        self.assertIn("Token Usage", usage)
        self.assertIn("1000", usage)  # agent input tokens from synthetic trace

    def test_run_judge_preserves_deadline_and_compacts_valid_json(self):
        import json as _json
        from evaluator import _run_judge

        captured = {}

        class _CaptureJudge:
            backend = "fake"

            def model_for(self, vision=False):
                return "fake-judge"

            def chat_json(self, messages, model=None, max_tokens=None):
                captured["prompt"] = messages[1]["content"]
                return {
                    "rationale_score": 5, "creative_score": 5,
                    "comparison_score": 5, "evidence_score": 5,
                    "verdict": "pass", "findings": [],
                }, LLMResult(text="{}", model="fake-judge", backend="fake", usage={"input_tokens": 10, "output_tokens": 5})

        trace = _synthetic_trace()
        # Inject oversized creative inspection prose (> 35k chars) to force compaction.
        big_insp = {
            "inspections": [
                {
                    "ad_id": "ad_13",
                    "frame_timestamps_s": [0.1, 2.5],
                    "inspection": {
                        "copy_summary": "short",
                        "people_objects_setting": ["x" * 1000 for _ in range(40)],
                    },
                }
            ]
        }
        metrics_t = get_performance_metrics("case_01", REQUEST["as_of"])
        ab_t = get_ab_tests("case_01", REQUEST["as_of"])
        scopes_t = get_eligible_scopes_and_limits("case_01", REQUEST["as_of"])
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_judge(
                "case_01", REQUEST, copy.deepcopy(PLAN), trace, metrics_t, ab_t, big_insp,
                _CaptureJudge(), Path(tmp), scopes_t=scopes_t,
                greedy_t=greedy_allocation_suggestion("case_01"),
                validation={"valid": True, "errors": []},
            )
        self.assertEqual(res["verdict"], "pass")
        body = captured["prompt"].split("Audit packet (JSON):\n", 1)[1].rsplit("\nReturn ONLY the JSON object.", 1)[0]
        self.assertLessEqual(len(body), 30000)
        parsed = _json.loads(body)
        self.assertEqual(parsed["request"]["decision_deadline"], REQUEST["decision_deadline"])
        self.assertIn("allocation_cap_audit", parsed)
        self.assertIn("validator_result", parsed)

    def test_rationale_numbers_allows_multi_scope_sums(self):
        plan = copy.deepcopy(PLAN)
        plan["rationale"] = "Allocations total $165 across Boston ($55) and Seattle ($110), leaving $15 unallocated."
        audit = audit_case("case_01", REQUEST, plan, _synthetic_trace(), judge_client=None)
        codes = {c["code"]: c["status"] for c in audit["reasoning"]["checks"]}
        self.assertEqual(codes.get("R_RATIONALE_NUMBERS_OK"), "pass", audit["reasoning"]["checks"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
