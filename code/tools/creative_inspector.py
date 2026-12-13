"""Creative inspection tool: copy/CTA + image/video VLM analysis, disk-cached.

Callers (the orchestrator) invoke this ONLY when a case needs it (variant
comparison, drop-off diagnosis, creative-edit recommendation). Results are
cached on disk keyed by (ad_id, media_hash) where media_hash is the SHA-256
over the ad's media file bytes (copy+CTA bytes when there is no media), so
the same asset appearing in many of the 500 cases is analyzed once. A cache
entry is reused only when its model and prompt version match the current
client configuration.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import sys

_CODE_DIR = Path(__file__).resolve().parents[1]
if str(_CODE_DIR) not in sys.path:  # llm_client.py lives in code/, tools is a subpackage
    sys.path.insert(0, str(_CODE_DIR))
from llm_client import LLMClient  # noqa: E402

from ._db import DATASET_DIR  # noqa: E402,F401  (re-exported for callers)
from .creatives import get_ad_creatives  # noqa: E402

PROMPT_VERSION = "creative-inspector-v1"
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.get(key) or _LOCKS.setdefault(key, threading.Lock())


def default_cache_dir() -> Path:
    override = os.environ.get("CREATIVE_CACHE_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[1] / ".cache" / "creative_inspections"


def media_hash_for(ad: dict[str, Any]) -> str:
    digest = hashlib.sha256()
    digest.update((ad.get("ad_copy") or "").encode("utf-8"))
    digest.update(b"\0")
    digest.update((ad.get("cta") or "").encode("utf-8"))
    for media_file in ad.get("media_files") or []:
        path = Path(media_file["resolved"])
        digest.update(b"\0")
        digest.update(media_file["path"].encode("utf-8"))
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _vlm_max_images(override: int | None = None) -> int:
    if override is not None:
        return max(1, int(override))
    raw = os.environ.get("VLM_MAX_IMAGES", "").strip()
    if not raw:
        return 3
    try:
        return max(1, int(raw))
    except ValueError:
        return 3


def _select_video_timestamps(
    duration: float,
    segments: list[dict[str, Any]],
    max_images: int,
) -> list[float]:
    """Select up to ``max_images`` clamped frame timestamps within ``[0, duration]``."""
    if duration <= 0:
        return []
    safe_end = max(0.0, duration - 0.1)
    hook = min(0.1, safe_end)
    best_cta: float | None = None
    if segments:
        best = max(segments, key=lambda s: (s.get("cta_clicks") or 0))
        best_start_sec = float(best.get("segment_start_s") or 0.0)
        best_cta = min(safe_end, best_start_sec + 0.5)

    if max_images == 1:
        times = {hook}
    elif max_images == 3:
        if best_cta is not None:
            times = {hook, min(safe_end, duration * 0.5), best_cta}
        else:
            times = {hook, min(safe_end, duration * 0.4), min(safe_end, duration * 0.75)}
    elif max_images >= 5:
        times = {
            hook,
            min(safe_end, duration * 0.25),
            min(safe_end, duration * 0.5),
            min(safe_end, duration * 0.75),
        }
        if best_cta is not None:
            times.add(best_cta)
    else:
        times = {hook}
        if best_cta is not None:
            times.add(best_cta)
        step_candidates = [
            min(safe_end, duration * (k / (max_images + 1)))
            for k in range(1, max_images + 1)
        ]
        for cand in step_candidates:
            if len({round(t, 2) for t in times}) >= max_images:
                break
            times.add(cand)

    deduped = sorted({round(min(max(0.0, float(t)), safe_end), 2) for t in times})
    return deduped[:max_images]


def _select_carousel_indices(total: int, max_images: int) -> list[int]:
    """Deterministically sample up to ``max_images`` indices preserving first, middle, last."""
    if total <= max_images:
        return list(range(total))
    if max_images == 1:
        return [0]
    if max_images == 2:
        return [0, total - 1]
    selected = {0, total // 2, total - 1}
    if max_images > 3:
        for k in range(1, max_images - 1):
            idx = round(k * (total - 1) / (max_images - 1))
            selected.add(idx)
            if len(selected) >= max_images:
                break
    return sorted(selected)[:max_images]


def _extract_video_frames(
    video_path: Path,
    segments: list[dict[str, Any]],
    tmpdir: Path,
    max_images: int | None = None,
) -> tuple[list[Path], list[float]]:
    """Extract up to ``max_images`` clamped frames for video inspection."""
    limit = _vlm_max_images(max_images)
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "json", str(video_path)],
            capture_output=True, text=True, timeout=30,
        )
        duration = float(json.loads(probe.stdout)["format"]["duration"])
    except Exception:
        return [], []
    if duration <= 0:
        return [], []
    timestamps = _select_video_timestamps(duration, segments, limit)
    frames: list[Path] = []
    used: list[float] = []
    for i, t in enumerate(timestamps):
        out = tmpdir / f"frame_{i}.jpg"
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video_path),
             "-frames:v", "1", "-vf", "scale=640:-1", str(out)],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode == 0 and out.exists():
            frames.append(out)
            used.append(round(float(t), 2))
    return frames, used


_INSPECTION_SCHEMA_HINT = (
    'Return ONLY a JSON object with keys: "copy_summary" (what the copy says, '
    'one sentence), "cta_meaning" (what action the CTA asks for), '
    '"visible_text" (headline/on-screen text actually visible or null), '
    '"people_objects_setting" (list of strings), "product_or_brand_visible" '
    '(string or null), "claims_or_offers" (list of strings), '
    '"opening_description" (first scene/frame description or null), '
    '"notable_elements" (list of concrete creative elements), '
    '"strengths" (list), "weaknesses" (list), '
    '"timestamp_refs" (list of {timestamp, element} for video moments that matter, else []). '
    "Describe only what is actually in the copy/image/video; do not invent metrics."
)


def inspect_creative(
    ad: dict[str, Any],
    llm_client: LLMClient,
    cache_dir: Path | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Inspect one ad creative (from get_ad_creatives), using the disk cache.

    When ``as_of`` is given, video segments reported after the cutoff are
    excluded from the inspection prompt/frames (post-as_of leakage guard);
    the filtered segment set is part of cache validation.
    """
    max_images = _vlm_max_images()
    cache_dir = cache_dir or default_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    media_hash = media_hash_for(ad)
    model = llm_client.model_for(vision=bool(ad.get("media_paths")))
    resolved_model = model or (
        f"{llm_client.backend}-config-default" if llm_client.backend == "codex-cli" else model
    )
    cache_path = cache_dir / f"{ad['ad_variant_id']}-{media_hash}.json"
    lock = _lock_for(str(cache_path))
    all_segments = ad.get("video_segments") or []
    segments = [
        s for s in all_segments
        if as_of is None or not s.get("reported_on") or s["reported_on"] <= as_of
    ]
    segment_ids = [s["segment_report_id"] for s in segments]

    with lock:
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if (
                    cached.get("ad_id") == ad["ad_variant_id"]
                    and cached.get("media_hash") == media_hash
                    and cached.get("model") in (resolved_model, "")
                    and cached.get("prompt_version") == PROMPT_VERSION
                    and cached.get("segment_report_ids") == segment_ids
                    and cached.get("max_images") == max_images
                ):
                    cached = dict(cached)
                    cached["cache_hit"] = True
                    cached["llm_call"] = None
                    return cached
            except (json.JSONDecodeError, OSError):
                pass  # corrupt cache entry: re-inspect and overwrite
        segment_summary = [
            {
                "segment_report_id": s["segment_report_id"],
                "delivery_id": s["delivery_id"],
                "range_s": [s["segment_start_s"], s["segment_end_s"]],
                "playbacks": [s["playbacks_at_start"], s["playbacks_at_end"]],
                "cta_clicks": s["cta_clicks"],
                "reported_on": s["reported_on"],
            }
            for s in segments
        ]
        existing_images = [
            mf for mf in (ad.get("media_files") or [])
            if mf.get("exists")
        ]
        carousel_note = ""
        selected_images = existing_images
        if ad.get("media_type") == "image" and len(existing_images) > max_images:
            indices = _select_carousel_indices(len(existing_images), max_images)
            selected_images = [existing_images[i] for i in indices]
            carousel_note = (
                f"Carousel note: {len(existing_images)} total slides exist; "
                f"attached {len(selected_images)} representative slides (indices {indices}).\n"
            )
        prompt_text = (
            "Inspect this advertisement creative for a media-planning decision.\n"
            f"Ad ID: {ad['ad_variant_id']}\nBrand: {ad.get('brand')}\n"
            f"Ad copy: {ad.get('ad_copy')}\nCTA label: {ad.get('cta')}\n"
            f"Media type: {ad.get('media_type')}\n"
            + carousel_note
            + (
                f"Video segment metrics (seconds from video start): {json.dumps(segment_summary)}\n"
                if segments
                else ""
            )
            + _INSPECTION_SCHEMA_HINT
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt_text}]
        frame_timestamps: list[float] = []
        frame_errors: list[str] = []
        with tempfile.TemporaryDirectory(prefix="frames-") as tmp:
            tmpdir = Path(tmp)
            if ad.get("media_type") == "image":
                for mf in selected_images:
                    content.append({"type": "image_path", "path": mf["resolved"]})
            elif ad.get("media_type") == "video":
                video = next((m for m in ad.get("media_files") or [] if m["exists"]), None)
                if video:
                    frames, frame_timestamps = _extract_video_frames(
                        Path(video["resolved"]), segments, tmpdir, max_images=max_images
                    )
                    if frames:
                        for fr in frames:
                            content.append({"type": "image_path", "path": str(fr)})
                    else:
                        frame_errors.append("ffmpeg frame extraction produced no frames; judged from segment metrics only")
            result = llm_client.chat_json(
                [{"role": "user", "content": content}], model=model
            )
        inspection, llm_result = result

        record: dict[str, Any] = {
            "ad_id": ad["ad_variant_id"],
            "media_hash": media_hash,
            "media_paths": ad.get("media_paths") or [],
            "media_type": ad.get("media_type"),
            "ad_copy": ad.get("ad_copy"),
            "cta": ad.get("cta"),
            "model": llm_result.model,
            "backend": llm_result.backend,
            "prompt_version": PROMPT_VERSION,
            "max_images": max_images,
            "cache_hit": False,
            "frame_timestamps_s": frame_timestamps,
            "frame_errors": frame_errors,
            "segment_report_ids": segment_ids,
            "video_segments": segment_summary,
            "inspection": inspection,
            "llm_call": {
                "usage": llm_result.usage,
                "latency_s": round(llm_result.latency_s, 3),
            },
        }
        tmp_path = cache_path.with_suffix(".tmp.json")
        tmp_path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp_path.replace(cache_path)
        return record


def inspect_creatives_for_case(
    case_id: str,
    ad_ids: list[str],
    reason: str,
    llm_client: LLMClient,
    cache_dir: Path | None = None,
    case_creatives: list[dict[str, Any]] | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Inspect the given ads for a case; returns inspections + cache/call counts."""
    if case_creatives is None:
        case_creatives = get_ad_creatives(case_id)["creatives"]
    by_id = {c["ad_variant_id"]: c for c in case_creatives}
    inspections: list[dict[str, Any]] = []
    for ad_id in ad_ids:
        ad = by_id.get(ad_id)
        if ad is None:
            inspections.append({"ad_id": ad_id, "error": "ad not found in case creatives"})
            continue
        inspections.append(inspect_creative(ad, llm_client, cache_dir=cache_dir, as_of=as_of))
    return {
        "case_id": case_id,
        "reason": reason,
        "inspections": inspections,
        "cache_hits": sum(1 for i in inspections if i.get("cache_hit")),
        "llm_calls": sum(1 for i in inspections if i.get("cache_hit") is False),
    }
