#!/usr/bin/env python3
"""Fetch Together batch results and write fiscal extract files."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import requests
from dotenv import load_dotenv

from fiscal_utils import append_log, load_country_flags, write_output_file, detect_country_from_text

API_BASE = "https://api.together.xyz"
BATCHES_ENDPOINT = f"{API_BASE}/v1/batches"
FILES_ENDPOINT = f"{API_BASE}/v1/files"
DEFAULT_OUTPUT_DIR = Path("logs/batch_jobs")


class BatchFetchError(RuntimeError):
    """Raised when retrieving batch results fails."""


def load_manifest(path: Path) -> Dict:
    if not path.exists():
        raise FileNotFoundError(f"Manifest file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def save_manifest(path: Path, manifest: Dict) -> None:
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def fetch_batch_status(api_key: str, batch_id: str) -> Dict:
    headers = {"Authorization": f"Bearer {api_key}"}
    response = requests.get(f"{BATCHES_ENDPOINT}/{batch_id}", headers=headers, timeout=60)
    response.raise_for_status()
    return response.json()


def download_file(api_key: str, file_id: str, destination: Path) -> Path:
    headers = {"Authorization": f"Bearer {api_key}"}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(f"{FILES_ENDPOINT}/{file_id}/content", headers=headers, timeout=300, stream=True) as response:
        response.raise_for_status()
        with destination.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    handle.write(chunk)
    return destination


def extract_content_from_response(response_body: Dict) -> str:
    choices = response_body.get("choices", [])
    if not choices:
        raise BatchFetchError("No choices returned in response body")
    try:
        return choices[0]["message"]["content"].strip()
    except (KeyError, IndexError) as exc:
        raise BatchFetchError(f"Unexpected response structure: {json.dumps(response_body, indent=2)}") from exc


def determine_output_path(
    extract_dir: Path,
    country_code: str,
    report_date: str,
    custom_id: str,
) -> Path:
    expected_id = f"{country_code}_{report_date}"
    if country_code and country_code != "UNK":
        filename = f"{expected_id}_fiscal.txt"
    elif custom_id:
        filename = f"{custom_id}_fiscal.txt"
    else:
        filename = f"{expected_id}_fiscal.txt"
    return extract_dir / filename


def process_output_lines(
    lines: List[str],
    manifest: Dict,
    flags_lookup: Dict[str, Dict[str, str]],
    extract_dir: Path,
    log_file: Path,
) -> Dict[str, int]:
    manifest_index = {row["custom_id"]: row for row in manifest.get("requests", [])}
    successes = 0
    failures = 0
    missing_manifest = 0

    for line in lines:
        if not line.strip():
            continue
        payload = json.loads(line)
        custom_id = payload.get("custom_id")
        response_data = payload.get("response", {})
        status_code = response_data.get("status_code")
        body = response_data.get("body", {})
        manifest_row = manifest_index.get(custom_id)

        if not manifest_row:
            print(f"Warning: custom_id {custom_id} not found in manifest; skipping.")
            missing_manifest += 1
            continue

        report_date = manifest_row["report_date"]
        source_file = Path(manifest_row.get("source_file", ""))
        detected_code = None
        detected_name = None
        if source_file.exists():
            detected_code, detected_name = detect_country_from_text(source_file, flags_lookup)

        country_code = detected_code or manifest_row.get("country_code") or "UNK"

        metadata_source = flags_lookup.get(country_code) or manifest_row.get("flags") or {}
        metadata = dict(metadata_source) if isinstance(metadata_source, dict) else {}
        if detected_name:
            metadata["country"] = detected_name
        elif "country" not in metadata:
            metadata["country"] = country_code

        manifest_row["country_code"] = country_code
        manifest_row["flags"] = metadata

        if status_code != 200:
            print(f"Failure: custom_id={custom_id} status_code={status_code}")
            append_log(log_file, country_code, report_date, {}, "error", "")
            failures += 1
            continue

        try:
            extract_content = extract_content_from_response(body)
        except BatchFetchError as exc:
            print(f"Failure parsing response for {custom_id}: {exc}")
            append_log(log_file, country_code, report_date, {}, "error", "")
            failures += 1
            continue

        usage = body.get("usage", {})
        request_id = body.get("id", response_data.get("id", ""))
        output_path = determine_output_path(extract_dir, country_code, report_date, custom_id)
        write_output_file(output_path, country_code, report_date, extract_content, metadata)
        expected_id = f"{country_code}_{report_date}"
        if custom_id != expected_id:
            legacy_path = extract_dir / f"{custom_id}_fiscal.txt"
            if legacy_path.exists() and legacy_path != output_path:
                legacy_path.unlink()
        append_log(log_file, country_code, report_date, usage, "success", request_id)
        print(f"Wrote extract for {country_code} ({report_date}) -> {output_path}")
        successes += 1

    return {
        "successes": successes,
        "failures": failures,
        "missing_manifest": missing_manifest,
    }


def read_output_file(path: Path) -> List[str]:
    with path.open("r", encoding="utf-8") as handle:
        return handle.readlines()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Together batch results and generate fiscal extracts.")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to the batch manifest JSON file.")
    parser.add_argument(
        "--batch-id",
        type=str,
        help="Override batch ID (defaults to ID from manifest).",
    )
    parser.add_argument(
        "--output-jsonl",
        type=Path,
        help="Optional path to store the downloaded output JSONL (defaults to manifest directory).",
    )
    parser.add_argument(
        "--error-jsonl",
        type=Path,
        help="Optional path to store any error JSONL returned by the batch.",
    )
    args = parser.parse_args()

    load_dotenv()
    api_key = os.getenv("TOGETHER_API_KEY")
    if not api_key:
        raise EnvironmentError("TOGETHER_API_KEY not found in environment. Please update your .env file.")

    manifest_path = args.manifest
    manifest = load_manifest(manifest_path)
    batch_id = args.batch_id or manifest.get("batch_id")
    if not batch_id:
        raise BatchFetchError("Batch ID not found; supply --batch-id or ensure manifest contains batch_id.")

    print(f"Checking batch {batch_id}...")
    batch_status = fetch_batch_status(api_key, batch_id)
    status = batch_status.get("status")
    print(f"Batch status: {status}")

    manifest["last_checked_at"] = datetime.utcnow().isoformat()
    manifest["status"] = status
    manifest.setdefault("history", []).append(
        {"checked_at": manifest["last_checked_at"], "status": status}
    )

    if status != "COMPLETED":
        save_manifest(manifest_path, manifest)
        print("Batch is not yet completed. Rerun this script later.")
        return

    output_file_id = batch_status.get("output_file_id")
    if not output_file_id:
        save_manifest(manifest_path, manifest)
        raise BatchFetchError("Batch completed but output_file_id missing.")

    output_path = args.output_jsonl
    if not output_path:
        base_dir = manifest_path.parent if manifest_path.parent != Path(".") else DEFAULT_OUTPUT_DIR
        output_path = base_dir / f"{batch_id}_output.jsonl"

    print(f"Downloading batch output to {output_path}...")
    download_file(api_key, output_file_id, output_path)
    manifest["output_file_id"] = output_file_id
    manifest["output_jsonl"] = str(output_path)

    error_file_id = batch_status.get("error_file_id")
    if error_file_id:
        error_path = args.error_jsonl
        if not error_path:
            base_dir = output_path.parent
            error_path = base_dir / f"{batch_id}_errors.jsonl"
        print(f"Downloading error file to {error_path}...")
        download_file(api_key, error_file_id, error_path)
        manifest["error_file_id"] = error_file_id
        manifest["error_jsonl"] = str(error_path)
    else:
        manifest["error_file_id"] = None

    flags_csv = manifest.get("flags_csv", "country_flags.csv")
    flags_lookup = load_country_flags(Path(flags_csv))
    extract_dir = Path(manifest.get("extract_dir", "data/fiscal_extracts"))
    log_file = Path(manifest.get("log_file", "logs/fiscal_extraction_batch_log.csv"))

    lines = read_output_file(output_path)
    stats = process_output_lines(lines, manifest, flags_lookup, extract_dir, log_file)

    manifest["last_processed_at"] = datetime.utcnow().isoformat()
    manifest["processed_counts"] = stats
    save_manifest(manifest_path, manifest)

    print(
        "Processing complete: {successes} succeeded, {failures} failed, {missing_manifest} missing.".format(
            **stats
        )
    )


if __name__ == "__main__":
    main()
