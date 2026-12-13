"""Offline agent tests with a scripted fake LLM (no network, no quota).

Covers: valid first-try planning, validator-error retry feeding exact
errors back, creative-inspector disk caching, and output CSV formatting.
Runnable directly: python3 code/tests/test_agent.py
"""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from agent import run_case  # noqa: E402
from llm_client import LLMResult  # noqa: E402
from main import OUTPUT_FIELDS, plan_to_row, write_output  # noqa: E402
from tools.creative_inspector import inspect_creative  # noqa: E402
from tools.creatives import get_ad_creatives  # noqa: E402

INSPECTION = {
    "copy_summary": "Order ahead in the app.",
    "cta_meaning": "Install the app now",
    "visible_text": "Order ahead in the app.",
    "people_objects_setting": ["phone in hand"],
    "product_or_brand_visible": "Starbucks app",
    "claims_or_offers": ["order ahead"],
    "opening_description": "phone shot",
    "notable_elements": ["phone shot at 00:03"],
    "strengths": ["clear next step"],
    "weaknesses": [],
    "timestamp_refs": [{"timestamp": "00:03-00:04", "element": "phone shot"}],
}

VALID_PLAN_01 = {
    "allocations": [
        {"ad_variant_id": "ad_12", "scope_id": "scope_110", "allocation_usd": 55},
        {"ad_variant_id": "ad_13", "scope_id": "scope_29", "allocation_usd": 110},
    ],
    "creative_recommendations": [],
    "comparisons": [],
    "evidence_refs": [
        {"source_id": "case_01", "detail": "$180 budget, 10% uninstall limit, cutoff 2026-06-05"},
        {"source_id": "scope_110", "detail": "Boston eligible placement"},
    ],
    "rationale": "Boston text passes the uninstall limit within its ad cap; Seattle video passes in its scope. Budget reconciles to $180.",
}


def _flatten(messages):
    parts = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    parts.append(str(part.get("text", "")))
    return "\n".join(parts)


class FakeLLM:
    backend = "fake"
    model = "fake-model"

    def __init__(self, planner_responses):
        self._planner = list(planner_responses)
        self.planner_calls = 0
        self.inspector_calls = 0

    def model_for(self, vision=False):
        return self.model

    def chat_json(self, messages, model=None, max_tokens=None):
        text = _flatten(messages)
        result = LLMResult(
            text="{}", model=model or self.model, backend="fake",
            usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            latency_s=0.01,
        )
        if "planning brain" in text:
            self.planner_calls += 1
            return copy.deepcopy(self._planner.pop(0)), result
        self.inspector_calls += 1
        return copy.deepcopy(INSPECTION), result


class TestAgentRunCase(unittest.TestCase):
    def test_valid_first_try_with_creative_inspection(self):
        fake = FakeLLM([VALID_PLAN_01])
        with tempfile.TemporaryDirectory() as tmp:
            outcome = run_case("case_01", fake, cache_dir=Path(tmp))
        self.assertTrue(outcome["valid"], outcome["trace"]["validation_attempts"])
        self.assertEqual(outcome["trace"]["retries"], 0)
        # case_01 has a completed A/B test: arm creatives must be inspected.
        self.assertTrue(outcome["trace"]["creative_inspection_trigger"]["triggered"])
        self.assertGreaterEqual(fake.inspector_calls, 1)
        plan = outcome["plan"]
        self.assertEqual(plan["unallocated_budget_usd"], 15)
        self.assertEqual(len(plan["decision_metrics_json"]), 4)
        self.assertEqual(plan["allocations_json"][0]["scope"], {"scope_id": "scope_110"})

    def test_retry_feeds_validator_errors_back(self):
        bad = copy.deepcopy(VALID_PLAN_01)
        bad["allocations"] = [
            {"ad_variant_id": "ad_13", "scope_id": "scope_110", "allocation_usd": 70}
        ]
        fake = FakeLLM([bad, VALID_PLAN_01])
        with tempfile.TemporaryDirectory() as tmp:
            outcome = run_case("case_01", fake, cache_dir=Path(tmp))
        self.assertTrue(outcome["valid"])
        self.assertEqual(outcome["trace"]["retries"], 1)
        self.assertEqual(fake.planner_calls, 2)
        first_errors = outcome["trace"]["validation_attempts"][0]["errors"]
        self.assertTrue(any("GUARDRAIL" in e for e in first_errors), first_errors)


class TestCreativeCache(unittest.TestCase):
    def test_second_inspection_is_cache_hit(self):
        creatives = get_ad_creatives("case_32")["creatives"]
        ad = next(c for c in creatives if c["media_type"] == "image")
        fake = FakeLLM([])
        with tempfile.TemporaryDirectory() as tmp:
            first = inspect_creative(ad, fake, cache_dir=Path(tmp))
            second = inspect_creative(ad, fake, cache_dir=Path(tmp))
            cached_files = list(Path(tmp).glob("*.json"))
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(fake.inspector_calls, 1)
        self.assertEqual(first["media_hash"], second["media_hash"])
        self.assertEqual(len(cached_files), 1)


class TestGreedyAllocator(unittest.TestCase):
    def test_suggestion_matches_all_37_sample_allocations(self):
        import csv as _csv
        import json as _json

        from tools.allocator import greedy_allocation_suggestion

        with (CODE_DIR.parent / "dataset" / "sample_output.csv").open(newline="", encoding="utf-8") as fh:
            sample = {r["case_id"]: r for r in _csv.DictReader(fh)}
        for case_id, row in sample.items():
            suggestion = greedy_allocation_suggestion(case_id)
            got = {
                (a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                for a in suggestion["allocations"]
            }
            want = {
                (a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                for a in _json.loads(row["allocations_json"])
            }
            self.assertEqual(got, want, case_id)
            self.assertEqual(float(suggestion["unallocated_budget_usd"]), float(row["unallocated_budget_usd"]), case_id)

    def test_headroom_case31(self):
        # case_31 ground truth: Northeast (scope_82) at cap, West Coast
        # (scope_61) has $7 room — the expansion candidate is West Coast.
        from tools.allocator import greedy_allocation_suggestion

        suggestion = greedy_allocation_suggestion("case_31")
        headroom = {h["scope_id"]: h for h in suggestion["headroom"]}
        self.assertEqual(headroom["scope_82"]["remaining_scope_cap_usd"], 0)
        self.assertEqual(headroom["scope_61"]["remaining_scope_cap_usd"], 7)
        totals = suggestion["funded_totals"]
        self.assertEqual(totals["historical_spend_usd"], 112)
        self.assertEqual(totals["qualifying_outcomes"], 33)
        self.assertEqual(totals["combined_cost_per_outcome_usd"], 3.39)


class TestInspectorAsOfFilter(unittest.TestCase):
    def test_future_segments_excluded_from_inspection(self):
        ad = {
            "ad_variant_id": "ad_12",
            "brand": "Starbucks",
            "ad_copy": "Order ahead in the app.",
            "cta": "Install Now",
            "media_path": "",
            "media_paths": [],
            "media_files": [],
            "media_type": None,
            "video_segments": [
                {"segment_report_id": "video-segment_01", "delivery_id": "delivery_03",
                 "segment_start_s": 0.0, "segment_end_s": 3.0, "playbacks_at_start": 100,
                 "playbacks_at_end": 90, "cta_clicks": 1, "reported_on": "2026-05-28"},
                {"segment_report_id": "video-segment_99", "delivery_id": "delivery_04",
                 "segment_start_s": 0.0, "segment_end_s": 3.0, "playbacks_at_start": 100,
                 "playbacks_at_end": 90, "cta_clicks": 1, "reported_on": "2026-06-08"},
            ],
        }
        fake = FakeLLM([])
        with tempfile.TemporaryDirectory() as tmp:
            record = inspect_creative(ad, fake, cache_dir=Path(tmp), as_of="2026-06-05")
        self.assertEqual(record["segment_report_ids"], ["video-segment_01"])
        self.assertEqual([s["segment_report_id"] for s in record["video_segments"]], ["video-segment_01"])


class TestAntigravityBackend(unittest.TestCase):
    def test_envelope_parsing_with_mocked_subprocess(self):
        import json as _json
        import llm_client as lc

        class _Proc:
            returncode = 0
            stderr = ""
            stdout = _json.dumps({
                "conversation_id": "conv-1",
                "status": "SUCCESS",
                "response": '{"ok": true}',
                "error": "",
                "duration_seconds": 1,
                "num_turns": 1,
                "usage": {"input_tokens": 123, "output_tokens": 7, "thinking_tokens": 3,
                          "cache_read_tokens": 0, "total_tokens": 130},
                "finished_reason": "stop",
            })

        calls = {}

        def fake_run(cmd, **kwargs):
            calls["cmd"] = cmd
            calls["kwargs"] = kwargs
            return _Proc()

        original = lc.subprocess.run
        lc.subprocess.run = fake_run
        try:
            client = lc.LLMClient(backend="antigravity-cli")
            self.assertEqual(client.model, "gemini-4-hydrogen-low")
            obj, result = client.chat_json([{"role": "user", "content": "hi"}])
        finally:
            lc.subprocess.run = original
        self.assertEqual(obj, {"ok": True})
        self.assertEqual(result.backend, "antigravity-cli")
        self.assertEqual(result.usage["input_tokens"], 123)
        self.assertTrue(any(str(a).startswith("--print=") for a in calls["cmd"]))
        self.assertIn("--model", calls["cmd"])


class TestOutputFormatting(unittest.TestCase):
    def test_csv_utf8_lf_compact_header(self):
        plan = {
            "case_id": "case_01",
            "allocations_json": [
                {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 55}
            ],
            "unallocated_budget_usd": 125,
            "decision_metrics_json": [],
            "creative_recommendations_json": [],
            "comparisons_json": [],
            "evidence_refs_json": [{"source_id": "case_01", "detail": "café — budget"}],
            "rationale": "ok",
        }
        row = plan_to_row(plan)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output.csv"
            write_output({"case_01": row}, ["case_01"], out)
            raw = out.read_bytes()
        self.assertNotIn(b"\r", raw)  # LF only
        text = raw.decode("utf-8")
        self.assertTrue(text.startswith(",".join(OUTPUT_FIELDS) + "\n"))
        # Compact single-line JSON inside the cell (CSV quoting doubles quotes).
        self.assertIn('"allocation_usd":55', row["allocations_json"])
        self.assertNotIn("\n", row["allocations_json"])
        self.assertIn("café — budget", text)  # raw UTF-8, not \uXXXX


class TestHardeningAndRouting(unittest.TestCase):
    def test_trigger_ignores_post_asof_video_dropoff(self):
        from agent import needs_creative_inspection

        req = {"case_id": "c1", "question": "Allocate budget.", "as_of": "2026-06-05"}
        metrics = [
            {
                "ad_variant_id": "ad_1",
                "scope": {"scope_id": "sc_1"},
                "primary": {"name": "cost_per_outcome", "value": 5.0, "status": "confirmed"},
                "secondary": {"status": "confirmed", "meets_limit": True},
            }
        ]
        creatives = [
            {
                "ad_variant_id": "ad_1",
                "media_type": "video",
                "ad_copy": "hello",
                "video_segments": [
                    {
                        "segment_report_id": "vs_future",
                        "delivery_id": "d_1",
                        "playbacks_at_start": 500,
                        "playbacks_at_end": 100,
                        "reported_on": "2026-06-10",
                    }
                ],
            }
        ]
        trig_before, _, _ = needs_creative_inspection(req, metrics, [], creatives, as_of="2026-06-05")
        self.assertFalse(trig_before)
        trig_after, reason_after, ads_after = needs_creative_inspection(req, metrics, [], creatives, as_of="2026-06-10")
        self.assertTrue(trig_after, reason_after)
        self.assertEqual(ads_after, ["ad_1"])

    def test_inspector_clamps_short_video_and_honors_vlm_max_images(self):
        import json as _json
        import os
        import tools.creative_inspector as ci

        times = ci._select_video_timestamps(
            duration=0.4,
            segments=[{"segment_start_s": 5.0, "cta_clicks": 20}],
            max_images=3,
        )
        self.assertLessEqual(len(times), 3)
        self.assertTrue(all(0.0 <= t < 0.4 for t in times), times)

        # Also test inspect_creative with VLM_MAX_IMAGES=3 on a carousel of 5 slides.
        with tempfile.TemporaryDirectory() as tmp:
            imgs = []
            for i in range(5):
                p = Path(tmp) / f"slide_{i}.jpg"
                p.write_bytes(b"fakejpg" + bytes([i]))
                imgs.append({"path": f"slide_{i}.jpg", "resolved": str(p), "exists": True, "media_type": "image"})
            ad = {
                "ad_variant_id": "ad_car",
                "brand": "B",
                "ad_copy": "carousel",
                "cta": "Shop",
                "media_paths": [f["path"] for f in imgs],
                "media_files": imgs,
                "media_type": "image",
                "video_segments": [],
            }
            seen = {}

            class _CapFakeLLM:
                backend = "fake"
                model = "fake-vlm"

                def model_for(self, vision=False):
                    return self.model

                def chat_json(self, messages, model=None, max_tokens=None):
                    seen["image_parts"] = [
                        p for p in messages[0]["content"] if isinstance(p, dict) and p.get("type") == "image_path"
                    ]
                    seen["text"] = messages[0]["content"][0]["text"]
                    return copy.deepcopy(INSPECTION), LLMResult(
                        text="{}", model=self.model, backend="fake", usage={"input_tokens": 1, "output_tokens": 1}
                    )

            old = os.environ.get("VLM_MAX_IMAGES")
            os.environ["VLM_MAX_IMAGES"] = "3"
            try:
                rec = inspect_creative(ad, _CapFakeLLM(), cache_dir=Path(tmp) / "cache")
            finally:
                if old is None:
                    os.environ.pop("VLM_MAX_IMAGES", None)
                else:
                    os.environ["VLM_MAX_IMAGES"] = old
            self.assertEqual(len(seen["image_parts"]), 3)
            self.assertIn("5 total slides", seen["text"])
            self.assertEqual(rec["max_images"], 3)

    def test_http_decoupled_routing_and_daily_quota_failover(self):
        import io
        import json as _json
        import os
        import urllib.error
        import llm_client as lc

        env_backup = {
            k: os.environ.get(k)
            for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_FALLBACK_MODELS",
                      "VLM_BASE_URL", "VLM_API_KEY", "VLM_MODEL", "VLM_FALLBACK_MODELS")
        }
        os.environ["LLM_BASE_URL"] = "https://llm.example/v1"
        os.environ["LLM_API_KEY"] = "key-llm"
        os.environ["LLM_MODEL"] = "model-primary"
        os.environ["LLM_FALLBACK_MODELS"] = "model-fallback"
        os.environ["VLM_BASE_URL"] = "https://vlm.example/v1"
        os.environ["VLM_API_KEY"] = "key-vlm"
        os.environ["VLM_MODEL"] = "vlm-primary"

        calls = []

        def fake_post(self_client, endpoint_url, api_key, payload):
            calls.append((endpoint_url, api_key, payload["model"]))
            if payload["model"] == "model-primary":
                raise urllib.error.HTTPError(
                    url=f"{endpoint_url}/chat/completions",
                    code=429,
                    msg="Too Many Requests",
                    hdrs={},
                    fp=io.BytesIO(b'{"error":{"message":"Rate limit reached on tokens per day (TPD)"}}'),
                )
            return {
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }

        orig_post = lc.LLMClient._http_post
        lc.LLMClient._http_post = fake_post
        try:
            client = lc.LLMClient(backend="http")
            obj_text, res_text = client.chat_json([{"role": "user", "content": "hi"}])
            with tempfile.TemporaryDirectory() as tmp:
                img = Path(tmp) / "a.jpg"
                img.write_bytes(b"img")
                obj_vis, res_vis = client.chat_json(
                    [{"role": "user", "content": [{"type": "text", "text": "see"}, {"type": "image_path", "path": str(img)}]}]
                )
        finally:
            lc.LLMClient._http_post = orig_post
            for k, v in env_backup.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.assertEqual(obj_text, {"ok": True})
        self.assertEqual(res_text.model, "model-fallback")
        self.assertEqual(obj_vis, {"ok": True})
        self.assertEqual(res_vis.model, "vlm-primary")
        self.assertEqual(
            calls,
            [
                ("https://llm.example/v1", "key-llm", "model-primary"),
                ("https://llm.example/v1", "key-llm", "model-fallback"),
                ("https://vlm.example/v1", "key-vlm", "vlm-primary"),
            ],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
