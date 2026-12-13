"""Tool 5: ad creatives for a case (copy/CTA/media) + video segment metrics.

Association is case-grounded, never filename-guessed: a creative is included
when its ad was delivered in one of the case's scopes, or when the ad belongs
to the request's campaign in the catalog. Both flags are reported per ad.
Six catalog ads carry carousel creatives whose media_path holds several
newline-separated paths (verified in ads.sqlite); each path is split,
resolved, and existence-checked individually.
Video segment rows are returned for the case's deliveries of that ad with
their reported_on dates (this signature has no as_of; callers enforcing a
cutoff must filter on reported_on themselves).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ._db import deliveries_for_scope, fetchall, get_dataset_dir, get_request, scopes_for_case

_MEDIA_TYPES = {".jpg": "image", ".jpeg": "image", ".png": "image", ".mp4": "video"}


def get_ad_creatives(case_id: str) -> dict[str, Any]:
    """Catalog copy/CTA + resolved media path + video segments, per relevant ad."""
    request = get_request(case_id)
    campaign_id = request["campaign_id"]

    delivered: dict[str, dict[str, Any]] = {}
    for scope in scopes_for_case(case_id):
        for delivery in deliveries_for_scope(scope["scope_id"]):
            slot = delivered.setdefault(
                delivery["ad_id"],
                {"scope_ids": set(), "delivery_ids": set(), "scope_eligible": {}},
            )
            slot["scope_ids"].add(scope["scope_id"])
            slot["delivery_ids"].add(delivery["delivery_id"])
            slot["scope_eligible"][scope["scope_id"]] = scope["eligible"] == 1

    ads = fetchall("ads.sqlite", "SELECT * FROM ads")
    relevant = [
        a
        for a in ads
        if a["ad_id"] in delivered or a["campaign_id"] == campaign_id
    ]
    relevant.sort(key=lambda a: a["ad_id"])

    segment_rows = fetchall(
        "video_segment_metrics.sqlite",
        "SELECT * FROM video_segment_metrics ORDER BY segment_report_id",
    )
    segments_by_delivery: dict[str, list[dict[str, Any]]] = {}
    for seg in segment_rows:
        segments_by_delivery.setdefault(seg["delivery_id"], []).append(seg)

    dataset_dir = get_dataset_dir()
    creatives: list[dict[str, Any]] = []
    for ad in relevant:
        slot = delivered.get(ad["ad_id"], {"scope_ids": set(), "delivery_ids": set(), "scope_eligible": {}})
        media_path = ad["media_path"] or ""
        media_paths = media_path.split()
        media_files = [
            {
                "path": p,
                "resolved": str(dataset_dir / p),
                "exists": (dataset_dir / p).exists(),
                "media_type": _MEDIA_TYPES.get(Path(p).suffix.lower()),
            }
            for p in media_paths
        ]
        resolved = (dataset_dir / media_paths[0]) if media_paths else None
        segments: list[dict[str, Any]] = []
        for delivery_id in sorted(slot["delivery_ids"]):
            for seg in segments_by_delivery.get(delivery_id, []):
                segments.append(
                    {
                        "segment_report_id": seg["segment_report_id"],
                        "delivery_id": delivery_id,
                        "segment_start_ms": seg["segment_start_ms"],
                        "segment_end_ms": seg["segment_end_ms"],
                        "segment_start_s": seg["segment_start_ms"] / 1000,
                        "segment_end_s": seg["segment_end_ms"] / 1000,
                        "playbacks_at_start": seg["playbacks_at_start"],
                        "playbacks_at_end": seg["playbacks_at_end"],
                        "cta_clicks": seg["cta_clicks"],
                        "reported_on": seg["reported_on"],
                    }
                )
        segments.sort(key=lambda s: (s["delivery_id"], s["segment_start_ms"]))
        creatives.append(
            {
                "ad_variant_id": ad["ad_id"],
                "campaign_id": ad["campaign_id"],
                "is_request_campaign": ad["campaign_id"] == campaign_id,
                "ad_source": ad["ad_source"],
                "brand": ad["brand"],
                "ad_copy": ad["ad_copy"],
                "cta": ad["cta"],
                "media_path": media_path,
                "media_paths": media_paths,
                "media_files": media_files,
                "media_path_resolved": str(resolved) if resolved else None,
                "media_exists": bool(media_files and all(f["exists"] for f in media_files)),
                "media_type": media_files[0]["media_type"] if media_files else None,
                "delivered_in_case_scopes": bool(slot["delivery_ids"]),
                "case_scope_ids": sorted(slot["scope_ids"]),
                "case_scope_eligible": slot["scope_eligible"],
                "case_delivery_ids": sorted(slot["delivery_ids"]),
                "video_segments": segments,
            }
        )

    return {"case_id": case_id, "campaign_id": campaign_id, "creatives": creatives}
