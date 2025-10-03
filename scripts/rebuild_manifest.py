#!/usr/bin/env python3
"""Rebuild a batch manifest for Together fiscal extraction runs."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
from together import Together

from fiscal_utils import load_country_flags


def parse_custom_id(custom_id: str) -> tuple[str, str]:
    """Split custom id like BRA_2025-01-01 into (country_code, report_date)."""
    parts = custom_id.split("_", maxsplit=1)
    if len(parts) != 2:
        raise ValueError(f"Unexpected custom_id format: {custom_id}")
    return parts[0].upper(), parts[1]


def read_requests(requests_file: Path) -> List[Dict]:
    requests: List[Dict] = []
    with requests_file.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            requests.append(json.loads(line))
    if not requests:
        raise ValueError(f"No requests found in {requests_file}")
    return requests


def build_manifest(
    batch_info: Dict,
    requests_payload: List[Dict],
    args: argparse.Namespace,
    flags_lookup: Dict[str, Dict[str, str]],
    created_at: str,
) -> Dict:
    first_body = requests_payload[0].get("body", {})
    manifest_requests: List[Dict] = []
    text_dir = Path(args.text_dir)

    for entry in requests_payload:
        custom_id = entry.get("custom_id")
        if not custom_id:
            raise ValueError("Request entry missing custom_id")
        country_code, report_date = parse_custom_id(custom_id)
        source_file = text_dir / f"{custom_id}.txt"
        manifest_requests.append(
            {
                "custom_id": custom_id,
                "country_code": country_code,
                "report_date": report_date,
                "source_file": str(source_file),
                "flags": flags_lookup.get(country_code, {}),
            }
        )

    manifest = {
        "created_at": created_at,
        "batch_id": batch_info.get("id"),
        "status": batch_info.get("status"),
        "input_file_id": batch_info.get("input_file_id"),
        "uploaded_file_id": args.uploaded_file_id or batch_info.get("input_file_id"),
        "request_count": batch_info.get("request_count", len(requests_payload)),
        "model": first_body.get("model"),
        "temperature": first_body.get("temperature", 0.0),
        "max_tokens": first_body.get("max_tokens"),
        "text_dir": str(args.text_dir),
        "extract_dir": str(args.extract_dir),
        "results_dir": str(args.results_dir),
        "log_file": str(args.log_file),
        "flags_csv": str(args.flags_csv),
        "requests_file": str(args.requests_file),
        "requests": manifest_requests,
        "description": args.description,
    }
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Recreate a batch manifest from an existing Together batch.")
    parser.add_argument("--batch-id", required=True, help="Together batch job ID.")
    parser.add_argument("--requests-file", type=Path, required=True, help="Path to the JSONL requests file used for the batch.")
    parser.add_argument("--output", type=Path, help="Where to write the rebuilt manifest JSON.")
    parser.add_argument("--text-dir", type=Path, default=Path("data/extracted_text"), help="Directory containing extracted text files.")
    parser.add_argument("--extract-dir", type=Path, default=Path("data/fiscal_extracts"), help="Target directory for fiscal extracts.")
    parser.add_argument("--results-dir", type=Path, default=Path("results"), help="Directory for other outputs.")
    parser.add_argument("--log-file", type=Path, default=Path("logs/fiscal_extraction_batch_log.csv"), help="Log file path for batch runs.")
    parser.add_argument("--flags-csv", type=Path, default=Path("country_flags.csv"), help="CSV file with country flags metadata.")
    parser.add_argument("--uploaded-file-id", type=str, help="Optional uploaded file ID if different from input_file_id.")
    parser.add_argument("--description", type=str, help="Optional description to include in the manifest.")
    args = parser.parse_args()

    if not args.requests_file.exists():
        raise FileNotFoundError(f"Requests file not found: {args.requests_file}")

    load_dotenv()
    api_key = os.getenv("TOGETHER_API_KEY")
    if not api_key:
        raise EnvironmentError("TOGETHER_API_KEY not found in environment. Please update your .env file.")

    client = Together(api_key=api_key)

    batch = client.batches.get_batch(args.batch_id)
    batch_info = batch.model_dump()

    # created_at might be datetime; ensure ISO string
    created_at_value = batch_info.get("created_at")
    if hasattr(created_at_value, "isoformat"):
        created_at = created_at_value.isoformat()
    elif isinstance(created_at_value, str):
        created_at = created_at_value
    else:
        created_at = datetime.utcnow().isoformat()

    requests_payload = read_requests(args.requests_file)
    flags_lookup = load_country_flags(args.flags_csv)

    manifest = build_manifest(batch_info, requests_payload, args, flags_lookup, created_at)

    output_path = args.output
    if not output_path:
        timestamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
        output_path = args.requests_file.parent / f"batch_manifest_rebuilt_{timestamp}.json"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Rebuilt manifest saved to {output_path}")


if __name__ == "__main__":
    main()
