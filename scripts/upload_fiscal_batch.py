#!/usr/bin/env python3
"""Create a Together batch job for fiscal extractions."""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Tuple

from dotenv import load_dotenv
from together import Together

from fiscal_utils import build_prompt, load_country_flags, parse_filename_metadata, detect_country_from_text

API_BASE = "https://api.together.xyz"
DEFAULT_MODEL = "moonshotai/Kimi-K2-Instruct-0905"
DEFAULT_TEMPERATURE = 0.0
SYSTEM_PROMPT = "You are an IMF fiscal analysis assistant who follows instructions precisely."


class BatchBuildError(RuntimeError):
    """Raised when building the batch requests fails."""


def parse_iso_date(value: str) -> date:
    """Argparse helper to parse YYYY-MM-DD dates."""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid date '{value}'. Use YYYY-MM-DD format.") from exc


def generate_requests(
    text_files: List[Path],
    flags_lookup: Dict[str, Dict[str, str]],
    model: str,
    temperature: float,
    max_tokens: int,
) -> Tuple[List[Dict], List[Dict]]:
    """Return batch request entries and manifest metadata rows."""
    requests_payload: List[Dict] = []
    manifest_rows: List[Dict] = []
    seen_ids: Dict[str, int] = {}

    for text_path in text_files:
        parsed_code, report_date = parse_filename_metadata(text_path)
        detected_code, detected_name = detect_country_from_text(text_path, flags_lookup)
        country_code = detected_code or parsed_code
        base_custom_id = f"{country_code}_{report_date}"
        index = seen_ids.get(base_custom_id, 0)
        custom_id = base_custom_id if index == 0 else f"{base_custom_id}_{index}"
        seen_ids[base_custom_id] = index + 1

        text_content = text_path.read_text(encoding="utf-8")
        prompt = build_prompt(text_content)

        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        requests_payload.append(
            {
                "custom_id": custom_id,
                "body": body,
            },
        )

        flags = dict(flags_lookup.get(country_code, {}))
        if detected_name:
            flags["country"] = detected_name

        manifest_rows.append(
            {
                "custom_id": custom_id,
                "country_code": country_code,
                "report_date": report_date,
                "source_file": str(text_path),
                "flags": flags,
            },
        )

    return requests_payload, manifest_rows


def serialize_requests(requests_payload: List[Dict], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as handle:
        for entry in requests_payload:
            handle.write(json.dumps(entry, ensure_ascii=False))
            handle.write("\n")


def upload_batch_file(client: Together, file_path: Path) -> Dict:
    response = client.files.upload(file=str(file_path), purpose="batch-api")
    return response.model_dump()


def create_batch(client: Together, input_file_id: str) -> Dict:
    batch_job = client.batches.create_batch(input_file_id, endpoint="/v1/chat/completions")
    return batch_job.model_dump()


def select_text_files(
    text_dir: Path,
    *,
    limit: int | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Path]:
    files = sorted(text_dir.glob("*.txt"))
    filtered: List[Path] = []
    for path in files:
        _, report_date_str = parse_filename_metadata(path)
        try:
            report_date = datetime.strptime(report_date_str, "%Y-%m-%d").date()
        except ValueError as exc:  # pragma: no cover - defensive parsing
            raise BatchBuildError(f"Invalid report date '{report_date_str}' in file {path.name}") from exc
        if start_date and report_date < start_date:
            continue
        if end_date and report_date > end_date:
            continue
        filtered.append(path)

    if limit is not None:
        filtered = filtered[:limit]
    if not filtered:
        raise BatchBuildError(f"No text files found in {text_dir} with the specified filters.")
    return filtered


def build_manifest(
    manifest_rows: List[Dict],
    batch_response: Dict,
    file_response: Dict,
    args: argparse.Namespace,
    jsonl_path: Path,
    description: str | None,
) -> Dict:
    timestamp = datetime.utcnow().isoformat()
    manifest = {
        "created_at": timestamp,
        "batch_id": batch_response.get("id"),
        "status": batch_response.get("status"),
        "input_file_id": batch_response.get("input_file_id"),
        "uploaded_file_id": file_response.get("id"),
        "request_count": batch_response.get("request_count", len(manifest_rows)),
        "model": args.model,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
        "text_dir": str(args.text_dir),
        "extract_dir": str(args.extract_dir),
        "results_dir": str(args.results_dir),
        "log_file": str(args.log_file),
        "flags_csv": str(args.flags_csv),
        "requests_file": str(jsonl_path),
        "requests": manifest_rows,
        "description": description,
        "start_date": args.start_date.isoformat() if args.start_date else None,
        "end_date": args.end_date.isoformat() if args.end_date else None,
    }
    return manifest


def write_manifest(manifest: Dict, manifest_path: Path) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create batch extraction job for IMF fiscal reports.")
    parser.add_argument(
        "--text-dir",
        type=Path,
        default=Path("data/extracted_text"),
        help="Directory containing extracted text files.",
    )
    parser.add_argument(
        "--extract-dir",
        type=Path,
        default=Path("data/fiscal_extracts"),
        help="Target directory for fiscal extracts (used by fetch script).",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path("results"),
        help="Directory for intermediate outputs (if needed).",
    )
    parser.add_argument(
        "--flags-csv",
        type=Path,
        default=Path("country_flags.csv"),
        help="CSV file containing country flag metadata.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=Path("logs/fiscal_extraction_batch_log.csv"),
        help="CSV log file path.",
    )
    parser.add_argument(
        "--manifest-dir",
        type=Path,
        default=Path("logs/batch_jobs"),
        help="Directory to store batch manifest files.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help="Together model identifier to use.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=DEFAULT_TEMPERATURE,
        help="Sampling temperature for the model (default 0).",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=4096,
        help="Maximum completion tokens per request.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional limit on number of files to include in the batch (for testing).",
    )
    parser.add_argument(
        "--start-date",
        type=parse_iso_date,
        help="Optional start date (YYYY-MM-DD) to filter reports by report_date (inclusive).",
    )
    parser.add_argument(
        "--end-date",
        type=parse_iso_date,
        help="Optional end date (YYYY-MM-DD) to filter reports by report_date (inclusive).",
    )
    parser.add_argument(
        "--description",
        type=str,
        help="Optional description to include in the manifest metadata.",
    )
    args = parser.parse_args()

    load_dotenv()
    api_key = os.getenv("TOGETHER_API_KEY")
    if not api_key:
        raise EnvironmentError("TOGETHER_API_KEY not found in environment. Please update your .env file.")

    client = Together(api_key=api_key)

    if args.start_date and args.end_date and args.start_date > args.end_date:
        raise BatchBuildError("start-date cannot be after end-date.")

    text_files = select_text_files(
        args.text_dir,
        limit=args.limit,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    print(f"Found {len(text_files)} text files in {args.text_dir}")
    if args.start_date or args.end_date:
        date_range_parts = []
        if args.start_date:
            date_range_parts.append(f"start={args.start_date.isoformat()}")
        if args.end_date:
            date_range_parts.append(f"end={args.end_date.isoformat()}")
        print(f"Date filter applied ({', '.join(date_range_parts)})")

    flags_lookup = load_country_flags(args.flags_csv)

    requests_payload, manifest_rows = generate_requests(
        text_files,
        flags_lookup,
        args.model,
        args.temperature,
        args.max_tokens,
    )

    timestamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    jsonl_path = args.manifest_dir / f"batch_requests_{timestamp}.jsonl"
    serialize_requests(requests_payload, jsonl_path)
    print(f"Serialized batch input to {jsonl_path}")

    print("Uploading batch input file via Together SDK...")
    file_response = upload_batch_file(client, jsonl_path)
    file_id = file_response.get("id")
    if not file_id:
        raise BatchBuildError(f"Unexpected file upload response: {json.dumps(file_response, indent=2)}")
    print(f"Uploaded file_id={file_id}")

    print("Creating batch job...")
    batch_response = create_batch(client, file_id)
    batch_id = batch_response.get("id")
    status = batch_response.get("status")
    print(f"Batch created: id={batch_id} status={status}")

    manifest = build_manifest(manifest_rows, batch_response, file_response, args, jsonl_path, args.description)
    manifest_path = args.manifest_dir / f"batch_manifest_{timestamp}.json"
    write_manifest(manifest, manifest_path)
    print(f"Manifest saved to {manifest_path}")
    print(f"Run fetch_fiscal_batch.py --manifest {manifest_path} once the batch reports status COMPLETED.")


if __name__ == "__main__":
    main()
