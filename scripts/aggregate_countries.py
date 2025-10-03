#!/usr/bin/env python3
"""Dynamically aggregate fiscal extracts based on metadata filters."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from fiscal_utils import load_country_flags

HEADER_PREFIX = "==="  # used to locate country header block
DATE_FORMAT = "%Y-%m-%d"


@dataclass
class ExtractMetadata:
    path: Path
    country_code: str
    country_name: str
    report_date: datetime
    flags: Dict[str, str]

    def matches_flag(self, key: str) -> bool:
        return self.flags.get(key, "0") == "1"


def parse_header(path: Path) -> Optional[ExtractMetadata]:
    lines = []
    with path.open("r", encoding="utf-8") as handle:
        for _ in range(20):
            line = handle.readline()
            if not line:
                break
            lines.append(line.strip())
            if not line.strip():
                break
    if not lines or not lines[0].startswith(HEADER_PREFIX):
        return None

    header: Dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            header[key.strip()] = value.strip()

    country_line = lines[0].strip("= ")
    country_code = header.get("Country Code", "").upper()
    report_date_str = header.get("Report Date")
    if not country_code or not report_date_str:
        return None

    report_date = datetime.strptime(report_date_str, DATE_FORMAT)

    flags: Dict[str, str] = {}
    for key, value in header.items():
        key_lower = key.lower()
        if "flags" in key_lower:
            entries = [entry.strip() for entry in value.split(";") if entry.strip()]
            for entry in entries:
                normalized = entry.lower()
                if normalized == "advanced economy":
                    flags["ae"] = "1"
                elif normalized == "emerging & developing economy":
                    flags["emde"] = "1"
                elif normalized == "emerging market":
                    flags["em"] = "1"
                elif normalized == "low-income developing country":
                    flags["lidc"] = "1"
                elif normalized == "latin america & caribbean":
                    flags["lac"] = "1"
                elif normalized == "middle east & central asia":
                    flags["meca"] = "1"
                elif normalized == "sub-saharan africa":
                    flags["ssa"] = "1"
                elif normalized == "asia":
                    flags["asia"] = "1"
                elif normalized == "commonwealth of independent states":
                    flags["cis"] = "1"
                elif normalized == "europe":
                    flags["eur"] = "1"
                elif normalized == "north america & caribbean":
                    flags["namrc"] = "1"
                elif normalized == "fuel exporter":
                    flags["fuel_exporter"] = "1"
                elif normalized == "manufacturing exporter":
                    flags["manuf_exporter"] = "1"
                elif normalized == "services exporter":
                    flags["serv_exporter"] = "1"
                elif normalized == "commodity exporter (non-fuel)":
                    flags["commxfuel_exporter"] = "1"
                elif normalized == "diversified exporter":
                    flags["divers_exporter"] = "1"
                elif normalized == "g7 member":
                    flags["g7"] = "1"
                elif normalized == "g20 member":
                    flags["g20"] = "1"

    return ExtractMetadata(
        path=path,
        country_code=country_code,
        country_name=country_line,
        report_date=report_date,
        flags=flags,
    )


def load_extracts(extract_dir: Path) -> List[ExtractMetadata]:
    metadata: List[ExtractMetadata] = []
    for path in sorted(extract_dir.glob("*_fiscal.txt")):
        info = parse_header(path)
        if info:
            metadata.append(info)
    return metadata


def filter_by_codes(records: Iterable[ExtractMetadata], codes: Sequence[str]) -> List[ExtractMetadata]:
    code_set = {code.upper() for code in codes}
    return [record for record in records if record.country_code in code_set]


def filter_by_flag(records: Iterable[ExtractMetadata], flag: str, required: bool = True) -> List[ExtractMetadata]:
    if required:
        return [record for record in records if record.matches_flag(flag)]
    return [record for record in records if not record.matches_flag(flag)]


def filter_by_date_range(
    records: Iterable[ExtractMetadata],
    after: Optional[str],
    before: Optional[str],
) -> List[ExtractMetadata]:
    start = datetime.strptime(after, DATE_FORMAT) if after else None
    end = datetime.strptime(before, DATE_FORMAT) if before else None
    result: List[ExtractMetadata] = []
    for record in records:
        if start and record.report_date < start:
            continue
        if end and record.report_date > end:
            continue
        result.append(record)
    return result


def summarize(records: Sequence[ExtractMetadata]) -> str:
    if not records:
        return "No records matched the given filters."
    min_date = min(record.report_date for record in records).date()
    max_date = max(record.report_date for record in records).date()
    lines = [
        f"Countries: {len(records)}",
        f"Report dates: {min_date} -> {max_date}",
    ]
    return "\n".join(lines)


def build_output(records: Sequence[ExtractMetadata], title: str) -> str:
    lines = [
        "AGGREGATED FISCAL EXTRACTS",
        f"Generated: {datetime.utcnow().date()}",
        f"Selection: {title}",
        f"Countries: {len(records)}",
        "",
        "=" * 78,
        "",
    ]
    for record in records:
        lines.append(f"=== {record.country_name} ===")
        lines.append(f"Source: {record.path.name}")
        lines.append("")
        lines.append(record.path.read_text(encoding="utf-8"))
        lines.append("\n" + "=" * 78 + "\n")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Aggregate fiscal extracts by metadata filters.")
    parser.add_argument("--extract-dir", type=Path, default=Path("data/fiscal_extracts"), help="Directory containing fiscal extracts.")
    parser.add_argument("--output", type=Path, required=True, help="Path to write the aggregated output.")
    parser.add_argument("--income", nargs="*", help="Income flags to include (AE, EMDE, EM, LIDC).")
    parser.add_argument("--region", nargs="*", help="Region flags to include (ASIA, EUR, LAC, MECA, SSA, CIS, NAMRC).")
    parser.add_argument("--export", nargs="*", help="Export profile flags (fuel_exporter, manuf_exporter, serv_exporter, commxfuel_exporter, divers_exporter).")
    parser.add_argument("--membership", nargs="*", help="Membership flags (G7, G20).")
    parser.add_argument("--tourism", choices=["yes", "no"], help="Filter by services exporter flag.")
    parser.add_argument("--country-codes", nargs="*", help="Explicit list of ISO3 country codes to include.")
    parser.add_argument("--report-date-after", type=str, help="Include reports on/after this date (YYYY-MM-DD).")
    parser.add_argument("--report-date-before", type=str, help="Include reports on/before this date (YYYY-MM-DD).")
    parser.add_argument("--summary", action="store_true", help="Print summary and exit without writing file.")
    parser.add_argument("--title", type=str, default="Custom Selection", help="Title to include in the aggregated output.")
    args = parser.parse_args()

    records = load_extracts(args.extract_dir)

    if args.country_codes:
        records = filter_by_codes(records, args.country_codes)

    flag_groups = {
        "income": {"AE": "ae", "EMDE": "emde", "EM": "em", "LIDC": "lidc"},
        "region": {"ASIA": "asia", "EUR": "eur", "LAC": "lac", "MECA": "meca", "SSA": "ssa", "CIS": "cis", "NAMRC": "namrc"},
        "export": {
            "fuel_exporter": "fuel_exporter",
            "manufacturing": "manuf_exporter",
            "services": "serv_exporter",
            "commodity_non_fuel": "commxfuel_exporter",
            "diversified": "divers_exporter",
        },
        "membership": {"G7": "g7", "G20": "g20"},
    }

    for group_name, mapping in flag_groups.items():
        selected_flags: Optional[Sequence[str]] = getattr(args, group_name)
        if selected_flags:
            resolved_flags = []
            for flag in selected_flags:
                key = mapping.get(flag.upper(), mapping.get(flag))
                if not key:
                    parser.error(f"Unknown {group_name} flag: {flag}")
                resolved_flags.append(key)
            for flag in resolved_flags:
                records = filter_by_flag(records, flag)

    if args.tourism:
        use_services = args.tourism == "yes"
        records = filter_by_flag(records, "serv_exporter", required=use_services)

    records = filter_by_date_range(records, args.report_date_after, args.report_date_before)

    if args.summary:
        print(summarize(records))
        return

    output_text = build_output(records, args.title)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(output_text, encoding="utf-8")
    print(f"Aggregated file written to {args.output} (countries: {len(records)})")


if __name__ == "__main__":
    main()
