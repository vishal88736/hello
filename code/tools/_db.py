"""Shared database/path helpers for the deterministic tool layer.

Path convention: this module lives at ``<repo>/code/tools/_db.py`` so the
repository root is two parents up. All dataset access is read-only and the
participant inputs under ``dataset/`` are never modified.
"""

from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
DATASET_DIR: Path = REPO_ROOT / "dataset"
_REQUESTS_CSV: Path | None = None


def get_dataset_dir() -> Path:
    """Return the currently configured dataset directory."""
    return DATASET_DIR


@contextmanager
def connect(db_filename: str) -> Iterator[sqlite3.Connection]:
    """Open a dataset SQLite file read-only; rows come back as dicts via fetchall()."""
    db_path = (DATASET_DIR / db_filename).resolve()
    conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def fetchall(db_filename: str, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with connect(db_filename) as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def fetchone(db_filename: str, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = fetchall(db_filename, sql, params)
    return rows[0] if rows else None


def validate_date(value: str, field: str = "as_of") -> str:
    """Require an ISO ``YYYY-MM-DD`` date; ISO dates compare correctly as strings."""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be YYYY-MM-DD, got {value!r}") from exc
    return value


def _id_number(record_id: str) -> int:
    """Numeric suffix of an id like ``outcome-report_5217`` (0 if none)."""
    try:
        return int(str(record_id).rsplit("_", 1)[-1])
    except (ValueError, IndexError):
        return 0


def latest_report(rows: list[dict[str, Any]], id_key: str) -> dict[str, Any] | None:
    """Latest snapshot row by (reported_on, numeric id suffix).

    Report stores hold snapshots for a delivery: a pending placeholder
    (count/numerator NULL, settles_on in the future) is superseded by the
    settled row reported at/after settles_on, and numeric->numeric duplicate
    rows are corrections. Summing snapshots would double-count one cohort,
    so the latest reported row wins. Callers filter ``reported_on <= as_of``
    first, so rows after the cutoff never leak in.
    """
    if not rows:
        return None
    return max(rows, key=lambda r: (r.get("reported_on") or "", _id_number(str(r.get(id_key, "")))))


def _read_requests(path: Path) -> dict[str, dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {row["case_id"]: row for row in csv.DictReader(fh)}


_REQUEST_CACHE: dict[str, dict[str, Any]] | None = None


def configure_dataset(
    dataset_dir: str | Path | None = None,
    requests_csv: str | Path | None = None,
) -> Path:
    """Configure active dataset directory and/or override requests CSV, resetting cache.

    Calling with both arguments ``None`` resets to the repo's default ``dataset/``
    and clears any CSV override. When ``requests_csv`` is supplied, it loads with
    highest precedence on top of any default CSVs present in ``dataset_dir``.
    """
    global DATASET_DIR, _REQUESTS_CSV, _REQUEST_CACHE
    if dataset_dir is None and requests_csv is None:
        DATASET_DIR = REPO_ROOT / "dataset"
        _REQUESTS_CSV = None
    else:
        if dataset_dir is not None:
            DATASET_DIR = Path(dataset_dir)
            if requests_csv is None:
                _REQUESTS_CSV = None
        if requests_csv is not None:
            _REQUESTS_CSV = Path(requests_csv)
    _REQUEST_CACHE = None
    if requests_csv is not None:
        load_all_requests()
    return DATASET_DIR


def load_all_requests() -> dict[str, dict[str, Any]]:
    """Load request rows keyed by case_id from dataset defaults and/or override CSV.

    Default fallback merges ``sample_marketing_requests.csv`` and
    ``marketing_requests.csv`` if present in ``DATASET_DIR``. When
    ``configure_dataset(requests_csv=...)`` is active, that CSV is loaded with
    highest precedence.
    """
    global _REQUEST_CACHE
    if _REQUEST_CACHE is None:
        merged: dict[str, dict[str, Any]] = {}
        for default_name in ("sample_marketing_requests.csv", "marketing_requests.csv"):
            default_path = DATASET_DIR / default_name
            if default_path.exists():
                merged.update(_read_requests(default_path))
        if _REQUESTS_CSV is not None:
            merged.update(_read_requests(_REQUESTS_CSV))
        _REQUEST_CACHE = merged
    return _REQUEST_CACHE


def get_request(case_id: str) -> dict[str, Any]:
    """Raw request row (all values strings as in the CSV). KeyError if unknown."""
    requests = load_all_requests()
    if case_id not in requests:
        raise KeyError(f"unknown case_id: {case_id!r}")
    return requests[case_id]


def scopes_for_case(case_id: str) -> list[dict[str, Any]]:
    return fetchall(
        "case_scopes.sqlite",
        "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
        (case_id,),
    )


def deliveries_for_scope(scope_id: str) -> list[dict[str, Any]]:
    return fetchall(
        "delivery_report.sqlite",
        "SELECT * FROM delivery_report WHERE scope_id = ? ORDER BY delivery_id",
        (scope_id,),
    )


def float_or_none(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    return float(raw)
