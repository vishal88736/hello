"""Tool 1: campaign briefs (dataset/campaign_briefs/*.md)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ._db import DATASET_DIR, get_dataset_dir

BRIEFS_DIR: Path = DATASET_DIR / "campaign_briefs"
_CAMPAIGN_ID_RE = re.compile(r"\*\*Campaign ID\*\*\s*`([^`]+)`")


def _parse_brief_text(text: str) -> dict[str, Any]:
    """Split a brief into title + ``##`` sections; extract criteria bullets."""
    title = ""
    sections: dict[str, str] = {}
    current: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(body).strip()
            current = line[3:].strip()
            body = []
        elif current is not None:
            body.append(line)
    if current is not None:
        sections[current] = "\n".join(body).strip()

    def bullet(label: str) -> str | None:
        criteria = sections.get("Success criteria", "")
        match = re.search(rf"\*\*{re.escape(label)}\*\*\s*(.+)", criteria)
        return match.group(1).strip() if match else None

    budget_lines = [
        line.strip()
        for line in sections.get("Budget", "").splitlines()
        if line.strip().startswith("-")
    ]
    return {
        "title": title,
        "sections": sections,
        "primary_metric_text": bullet("Primary metric"),
        "qualifying_outcome_text": bullet("Qualifying outcome"),
        "budget_lines": budget_lines,
    }


def get_campaign_brief(campaign_id: str) -> dict[str, Any]:
    """Load the brief for ``campaign_id`` from ``<dataset_dir>/campaign_briefs/``.

    The campaign_id -> file mapping is built from each brief's own
    ``**Campaign ID**`` line, never from filenames. Raises KeyError for an
    unknown campaign_id.
    """
    dataset_dir = get_dataset_dir()
    briefs_dir = dataset_dir / "campaign_briefs"
    for path in sorted(briefs_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        match = _CAMPAIGN_ID_RE.search(text)
        if match and match.group(1).strip() == campaign_id:
            parsed = _parse_brief_text(text)
            try:
                rel_path = path.relative_to(dataset_dir.parent).as_posix()
            except ValueError:
                rel_path = path.as_posix()
            return {
                "campaign_id": campaign_id,
                "path": rel_path,
                "title": parsed["title"],
                "sections": parsed["sections"],
                "primary_metric_text": parsed["primary_metric_text"],
                "qualifying_outcome_text": parsed["qualifying_outcome_text"],
                "budget_lines": parsed["budget_lines"],
                "raw_text": text,
            }
    raise KeyError(f"unknown campaign_id: {campaign_id!r} (no brief declares it)")
