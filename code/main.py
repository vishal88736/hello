"""Entrypoint: run the campaign agent over marketing requests.

Default: python3 code/main.py
  reads dataset/marketing_requests.csv, writes output.csv at the repo root
  (UTF-8, LF, compact JSON, the exact 8 required columns), resumes from an
  existing output file, and checkpoints after every case.

Flags: --input, --output, --limit, --workers, --resume/--no-resume,
--traces-dir, --cache-dir, --max-retries, --model, --vlm-model (env
LLM_MODEL/VLM_MODEL also honoured), --backend.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent import run_case  # noqa: E402
from llm_client import LLMClient, LLMError  # noqa: E402
from tools._db import configure_dataset  # noqa: E402
from tools.creative_inspector import default_cache_dir  # noqa: E402

OUTPUT_FIELDS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]
_JSON_FIELDS = [f for f in OUTPUT_FIELDS if f.endswith("_json")]


def plan_to_row(plan: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"case_id": plan["case_id"]}
    for field in _JSON_FIELDS:
        row[field] = json.dumps(plan.get(field) or [], ensure_ascii=False, separators=(",", ":"))
    unallocated = plan.get("unallocated_budget_usd", 0)
    row["unallocated_budget_usd"] = int(unallocated) if float(unallocated).is_integer() else float(unallocated)
    # Single-line rationale (whitespace-normalized) so the CSV stays one
    # physical line per record.
    row["rationale"] = " ".join(str(plan.get("rationale") or "").split())
    return row


def write_output(rows_by_case: dict[str, dict[str, Any]], order: list[str], output_path: Path) -> None:
    """Atomically rewrite output.csv (UTF-8, LF) with completed rows in input order."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(output_path.parent), suffix=".tmp.csv")
    try:
        with open(fd, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=OUTPUT_FIELDS, lineterminator="\n")
            writer.writeheader()
            for case_id in order:
                if case_id in rows_by_case:
                    writer.writerow(rows_by_case[case_id])
        Path(tmp_name).replace(output_path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_existing_output(output_path: Path) -> dict[str, dict[str, Any]]:
    if not output_path.exists():
        return {}
    with output_path.open(newline="", encoding="utf-8") as fh:
        return {row["case_id"]: row for row in csv.DictReader(fh) if row.get("case_id")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Multimodal campaign agent")
    parser.add_argument("--input", default=str(REPO_ROOT / "dataset" / "marketing_requests.csv"))
    parser.add_argument("--dataset-dir", default=str(REPO_ROOT / "dataset"),
                        help="directory containing SQLite stores, campaign_briefs/, and media/")
    parser.add_argument("--output", default=str(REPO_ROOT / "output.csv"))
    parser.add_argument("--limit", type=int, default=None, help="process at most N input rows this run")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--resume", dest="resume", action="store_true", default=True,
                        help="resume from existing output rows (default)")
    parser.add_argument("--no-resume", dest="resume", action="store_false")
    parser.add_argument("--traces-dir", default=str(CODE_DIR / "traces"))
    parser.add_argument("--cache-dir", default=str(default_cache_dir()))
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--backend", default=None, help="auto|http|opencode-cli|codex-cli|antigravity-cli")
    parser.add_argument("--model", default=None)
    parser.add_argument("--vlm-model", default=None)
    args = parser.parse_args(argv)

    import os

    if args.vlm_model:
        os.environ["VLM_MODEL"] = args.vlm_model

    configure_dataset(dataset_dir=args.dataset_dir, requests_csv=args.input)

    input_path = Path(args.input)
    output_path = Path(args.output)
    traces_dir = Path(args.traces_dir)
    cache_dir = Path(args.cache_dir)

    with input_path.open(newline="", encoding="utf-8") as fh:
        requests = list(csv.DictReader(fh))
    order_all = [r["case_id"] for r in requests]
    if args.limit is not None:
        requests = requests[: args.limit]
    order = [r["case_id"] for r in requests]

    existing = read_existing_output(output_path) if args.resume else {}
    rows_by_case: dict[str, dict[str, Any]] = {
        cid: existing[cid] for cid in order if cid in existing
    }
    todo = [cid for cid in order if cid not in rows_by_case]
    if rows_by_case:
        print(f"resume: {len(rows_by_case)} rows already in {output_path}; {len(todo)} to run", flush=True)

    try:
        client = LLMClient(backend=args.backend, model=args.model)
    except LLMError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"backend={client.backend} model={client.model} vlm_model={client.model_for(True)}", flush=True)

    def _run(cid: str):
        return run_case(cid, client, traces_dir=traces_dir, cache_dir=cache_dir,
                        max_retries=args.max_retries)

    valid_count = 0
    invalid_count = 0
    failed: list[str] = []
    started = time.time()
    if todo:
        write_output(rows_by_case, order, output_path)  # checkpoint header/resumed rows now
    if args.workers > 1 and len(todo) > 1:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(_run, cid): cid for cid in todo}
            for future in as_completed(futures):
                cid = futures[future]
                try:
                    result = future.result()
                except Exception as exc:  # keep checkpointing the rest
                    failed.append(cid)
                    print(f"{cid}: FAILED ({exc})", flush=True)
                    continue
                rows_by_case[cid] = plan_to_row(result["plan"])
                write_output(rows_by_case, order, output_path)
                ok = result["valid"]
                valid_count += ok
                invalid_count += (not ok)
                print(f"{cid}: {'valid' if ok else 'INVALID'} retries={result['trace']['retries']} "
                      f"tokens={result['trace']['token_totals']}", flush=True)
    else:
        for cid in todo:
            try:
                result = _run(cid)
            except Exception as exc:
                failed.append(cid)
                print(f"{cid}: FAILED ({exc})", flush=True)
                continue
            rows_by_case[cid] = plan_to_row(result["plan"])
            write_output(rows_by_case, order, output_path)
            ok = result["valid"]
            valid_count += ok
            invalid_count += (not ok)
            print(f"{cid}: {'valid' if ok else 'INVALID'} retries={result['trace']['retries']} "
                  f"tokens={result['trace']['token_totals']}", flush=True)

    write_output(rows_by_case, order, output_path)
    elapsed = time.time() - started
    print(
        f"done: wrote {len(rows_by_case)} rows to {output_path} "
        f"(valid={valid_count} invalid={invalid_count} failed={len(failed)} {failed}) "
        f"in {elapsed:.1f}s",
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
