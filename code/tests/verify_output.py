"""Strict output.csv verifier (Phase 5).

Checks: exact header vs dataset/output.csv template; exactly one data row
per scored case_id (no duplicates/missing/extra); UTF-8 + LF only; every
*_json cell is a single-line compact JSON array with no NaN/Infinity;
100% validate_plan pass rate. Exits 1 on any failure. Never edits output.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_DIR.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from tools import validate_plan  # noqa: E402

_JSON_FIELDS = [
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
]


def _reject_constant(value):
    raise ValueError(f"forbidden JSON constant {value}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Strictly verify generated output.csv")
    parser.add_argument("--output", default=str(REPO_ROOT / "output.csv"))
    parser.add_argument("--requests", default=str(REPO_ROOT / "dataset" / "marketing_requests.csv"))
    parser.add_argument("--template", default=str(REPO_ROOT / "dataset" / "output.csv"))
    parser.add_argument("--skip-validate", action="store_true")
    args = parser.parse_args(argv)

    failures: list[str] = []
    output_path = Path(args.output)
    raw = output_path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        print(f"FAIL: output is not valid UTF-8: {exc}")
        return 1
    if b"\r" in raw:
        failures.append("CRLF line endings present (must be LF only)")
    if re.search(r"(?<![\w\"])(NaN|Infinity|-Infinity)(?![\w\"])", text):
        failures.append("raw NaN/Infinity token found in file")

    template_header = Path(args.template).read_text(encoding="utf-8").splitlines()[0]
    lines = text.splitlines()
    if not lines or lines[0] != template_header:
        failures.append(f"header mismatch: got {lines[0] if lines else ''!r} expected {template_header!r}")

    with output_path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    with Path(args.requests).open(newline="", encoding="utf-8") as fh:
        expected_ids = [r["case_id"] for r in csv.DictReader(fh)]

    ids = [r.get("case_id") for r in rows]
    if len(rows) != len(expected_ids):
        failures.append(f"row count {len(rows)} != expected {len(expected_ids)}")
    if len(set(ids)) != len(ids):
        failures.append("duplicate case_id rows present")
    if set(ids) != set(expected_ids):
        missing = sorted(set(expected_ids) - set(ids))[:5]
        extra = sorted(set(ids) - set(expected_ids))[:5]
        failures.append(f"case_id coverage mismatch missing={missing} extra={extra}")

    json_errors = 0
    for row in rows:
        for field in _JSON_FIELDS:
            cell = row.get(field) or ""
            if "\n" in cell or "\r" in cell:
                failures.append(f"{row.get('case_id')}.{field}: contains newline (must be single-line)")
                json_errors += 1
                continue
            try:
                parsed = json.loads(cell, parse_constant=_reject_constant)
            except Exception as exc:
                failures.append(f"{row.get('case_id')}.{field}: invalid JSON: {exc}")
                json_errors += 1
                continue
            if not isinstance(parsed, list):
                failures.append(f"{row.get('case_id')}.{field}: not a JSON array")
                json_errors += 1
                continue
            redumped = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
            if redumped != cell:
                failures.append(f"{row.get('case_id')}.{field}: not compact canonical JSON")
                json_errors += 1
    phys_lines = text.count("\n")
    print(f"rows={len(rows)} physical_lines={phys_lines} json_errors={json_errors} has_cr={chr(13) in text}")

    validated = 0
    validation_failures: list[str] = []
    if not args.skip_validate:
        for row in rows:
            plan: dict = {"case_id": row["case_id"]}
            ok = True
            for field in _JSON_FIELDS:
                try:
                    plan[field] = json.loads(row[field])
                except Exception:
                    ok = False
                    break
            if not ok:
                validation_failures.append(f"{row['case_id']}: unparsable JSON cell")
                continue
            try:
                plan["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
            except Exception:
                validation_failures.append(f"{row['case_id']}: bad unallocated_budget_usd")
                continue
            plan["rationale"] = row.get("rationale") or ""
            result = validate_plan(row["case_id"], plan)
            if result["valid"]:
                validated += 1
            else:
                validation_failures.append(f"{row['case_id']}: {result['errors'][:3]}")
        print(f"validate_plan pass: {validated}/{len(rows)}")

    failures.extend(validation_failures[:20])
    if failures:
        print("FAIL:")
        for f in failures[:30]:
            print(f" - {f}")
        print(f"total failures listed: {len(failures)} (validation failures: {len(validation_failures)})")
        return 1
    print("PASS: output.csv strict verification succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
