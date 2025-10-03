"""Shared helpers for IMF fiscal extraction workflows."""

from __future__ import annotations

import csv
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Prompt template reused across extraction scripts.
EXTRACTION_PROMPT_TEMPLATE = """You are analyzing an IMF Article IV Staff Report. Extract content relevant to fiscal analysis for the IMF Fiscal Monitor from this report, following these guidelines:\n\nPRIORITY 1 - ALWAYS INCLUDE (extract as much as you can, preserve details):\n- Fiscal policy section of the report (include paragraph numbers)\n- Fiscal stance, recent fiscal measures, deficit and primary balance (levels, trends, projections)\n- Public debt levels and trajectory\n- Revenue and expenditure developments\n- Fiscal risks explicitly identified by IMF staff\n- Fiscal policy recommendations from IMF\n\nPRIORITY 2 - INCLUDE SUMMARY (extract key points, be concise):\n- Debt sustainability analysis results\n- Economic growth projections (as they affect fiscal revenues)\n- Inflation outlook (affects nominal revenues/spending)\n- Interest rate and financial conditions (affect debt service)\n- External sector developments (if they have fiscal implications)\n- Commodity price exposure (if fiscally significant)\n- Political economy constraints on fiscal policy\n- Social/distributional pressures affecting spending\n\nPRIORITY 3 - EXCLUDE:\n- Monetary policy details (unless directly fiscal)\n- Financial sector regulation\n- Structural reforms unrelated to fiscal policy\n- Detailed sectoral analysis\n- Historical background beyond last 2 years\n\nFORMATTING:\n- For full extractions, cite the paragraph numbers\n- Preserve specific numbers, dates, and projections\n- When summarizing Priority 2 content, keep to 1-2 sentences per topic\n- Target output length: 1000-1200 words, or 2-3 pages per country report\n\nIMPORTANT: Preserve the IMF's language and framing when discussing risks and recommendations. Include specific fiscal numbers (deficit as % of GDP, debt levels, etc.) whenever mentioned.\n\n---\n\nArticle IV Report Text:\n{text_content}\n"""

ALIAS_TO_ISO3 = {
    "ANT": "ATG",
    "CTE": "CIV",
    "DEM": "COD",
    "GRE": "GRD",
    "GUI": "GNB",
    "HAI": "HTI",
    "LIB": "LBY",
    "REP": "GNQ",
    "SAM": "WSM",
    "SIE": "SLE",
    "SLO": "SVK",
    "SOL": "SLB",
    "STK": "KNA",
    "STL": "LCA",
    "THE": "BHS",
    "UNI": "ARE",
    "VAN": "VUT",
    "PRI": "AND",
}

CUSTOM_FLAG_METADATA = {
    "KIN": {
        "iso3code": "KIN",
        "country": "Curacao & Sint Maarten",
        "ae": "0",
        "emde": "1",
        "em": "1",
        "lidc": "0",
        "lac": "1",
        "meca": "0",
        "ssa": "0",
        "asia": "0",
        "cis": "0",
        "eur": "0",
        "namrc": "0",
        "fuel_exporter": "0",
        "manuf_exporter": "0",
        "serv_exporter": "1",
        "commxfuel_exporter": "0",
        "divers_exporter": "1",
        "g7": "0",
        "g20": "0",
    },
    "XKX": {
        "iso3code": "XKX",
        "country": "Kosovo",
        "ae": "0",
        "emde": "1",
        "em": "1",
        "lidc": "0",
        "lac": "0",
        "meca": "0",
        "ssa": "0",
        "asia": "0",
        "cis": "0",
        "eur": "1",
        "namrc": "0",
        "fuel_exporter": "0",
        "manuf_exporter": "0",
        "serv_exporter": "0",
        "commxfuel_exporter": "0",
        "divers_exporter": "1",
        "g7": "0",
        "g20": "0",
    },
}


STOPWORDS_REMOVE = {"the", "of"}
STOPWORDS_REDUCE = STOPWORDS_REMOVE | {"republic", "democratic", "state", "states", "federal"}

SPECIAL_NAME_TO_ISO = {
    "democratic republic of timor leste": "TLS",
    "democratic republic of sao tome and principe": "STP",
    "democratic republic of the congo": "COD",
    "republic of the congo": "COG",
    "kingdom of the netherlands curacao and sint maarten": "KIN",
    "curacao and sint maarten": "KIN",
    "islamic republic of mauritania": "MRT",
    "islamic mauritania": "MRT",
    "principality of andorra": "AND",
    "andorra": "AND",
    "principality of liechtenstein": "LIE",
    "liechtenstein": "LIE",
}


def _sanitize_country_field(value: str) -> str:
    if not value:
        return ""
    value = value.replace('\r', ' ').replace('\n', ' ')
    value = re.sub(r'\s+', ' ', value)
    return value.strip()


def _ascii_country_name(value: str) -> str:
    sanitized = _sanitize_country_field(value)
    if not sanitized:
        return ""
    return unicodedata.normalize('NFKD', sanitized).encode('ascii', 'ignore').decode('ascii')


def normalize_country_name(name: str, drop_words: Optional[set[str]] = None) -> str:
    if not name:
        return ""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    ascii_name = ascii_name.replace("&", " and ")
    ascii_name = re.sub(r"[^a-zA-Z\s]", " ", ascii_name)
    words = [w for w in ascii_name.lower().split() if w]
    if drop_words:
        words = [w for w in words if w not in drop_words]
    return " ".join(words)

def detect_country_from_text(text_path: Path, flags_lookup: Dict[str, Dict[str, str]]) -> tuple[Optional[str], Optional[str]]:
    if not text_path.exists():
        return None, None
    try:
        content = text_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None, None

    lines = content.splitlines()[:200]
    sequences: List[str] = []
    buffer: List[str] = []

    def flush_buffer() -> None:
        nonlocal buffer
        if buffer:
            sequences.append(" ".join(buffer))
            buffer = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush_buffer()
            continue
        letters = sum(c.isalpha() for c in stripped)
        if letters == 0:
            flush_buffer()
            continue
        uppercase = sum(c.isupper() for c in stripped)
        ratio = uppercase / letters if letters else 0
        if ratio >= 0.6:
            buffer.append(stripped)
        else:
            flush_buffer()
    flush_buffer()

    if not sequences:
        return None, None

    name_to_iso: Dict[str, set[str]] = {}
    for iso_code, data in flags_lookup.items():
        country_name = _sanitize_country_field(data.get("country", ""))
        for drop in (None, STOPWORDS_REDUCE):
            normalized = normalize_country_name(country_name, drop)
            if normalized:
                name_to_iso.setdefault(normalized, set()).add(iso_code)

    for raw in sorted(sequences, key=len, reverse=True):
        raw_clean = re.sub(r"\s+", " ", raw).strip()
        candidate = re.split(r"\b20\d{2}\b", raw_clean)[0].strip() if re.search(r"\b20\d{2}\b", raw_clean) else raw_clean
        candidate = re.split(r"\b(STAFF|ARTICLE|PRESS|CONSULTATION|REVIEW|REPORT)\b", candidate, maxsplit=1)[0].strip()
        raw_clean = candidate or raw_clean
        normalized_full = normalize_country_name(raw_clean)
        if normalized_full in SPECIAL_NAME_TO_ISO:
            iso = SPECIAL_NAME_TO_ISO[normalized_full]
            country = _ascii_country_name(flags_lookup.get(iso, {}).get("country", raw_clean.title()))
            return iso, country

        normalized_reduced = normalize_country_name(raw_clean, STOPWORDS_REDUCE)
        for candidate in (normalized_full, normalized_reduced):
            if not candidate:
                continue
            if candidate in SPECIAL_NAME_TO_ISO:
                iso = SPECIAL_NAME_TO_ISO[candidate]
                country = _ascii_country_name(flags_lookup.get(iso, {}).get("country", raw_clean.title()))
                return iso, country
            iso_list = list(name_to_iso.get(candidate, []))
            if iso_list:
                if len(iso_list) == 1:
                    iso = iso_list[0]
                else:
                    if "democratic" in normalized_full and "COD" in iso_list:
                        iso = "COD"
                    elif "equatorial" in normalized_full and "GNQ" in iso_list:
                        iso = "GNQ"
                    else:
                        continue
                country = _ascii_country_name(flags_lookup.get(iso, {}).get("country", raw_clean.title()))
                return iso, country

    return None, None

FLAG_GROUPS: Dict[str, List[Tuple[str, str]]] = {
    "Income Flags": [
        ("ae", "Advanced Economy"),
        ("emde", "Emerging & Developing Economy"),
        ("em", "Emerging Market"),
        ("lidc", "Low-Income Developing Country"),
    ],
    "Region Flags": [
        ("lac", "Latin America & Caribbean"),
        ("meca", "Middle East & Central Asia"),
        ("ssa", "Sub-Saharan Africa"),
        ("asia", "Asia"),
        ("cis", "Commonwealth of Independent States"),
        ("eur", "Europe"),
        ("namrc", "North America & Caribbean"),
    ],
    "Export Profile": [
        ("fuel_exporter", "Fuel Exporter"),
        ("manuf_exporter", "Manufacturing Exporter"),
        ("serv_exporter", "Services Exporter"),
        ("commxfuel_exporter", "Commodity Exporter (Non-Fuel)"),
        ("divers_exporter", "Diversified Exporter"),
    ],
    "Membership": [
        ("g7", "G7 Member"),
        ("g20", "G20 Member"),
    ],
}


def load_country_flags(csv_path: Path) -> Dict[str, Dict[str, str]]:
    """Load country flag metadata keyed by ISO3 code."""
    if not csv_path.exists():
        return {}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        lookup: Dict[str, Dict[str, str]] = {}
        for row in reader:
            iso3 = row.get("iso3code", "").strip().upper()
            if not iso3:
                continue
            row["iso3code"] = iso3
            row["country"] = _sanitize_country_field(row.get("country", ""))
            lookup[iso3] = row

    for alias, target in ALIAS_TO_ISO3.items():
        target_row = lookup.get(target)
        if target_row:
            alias_row = target_row.copy()
            alias_row.setdefault('iso3code', alias)
            alias_row['country'] = _sanitize_country_field(alias_row.get('country', alias))
            lookup.setdefault(alias, alias_row)

    for alias, metadata in CUSTOM_FLAG_METADATA.items():
        alias_key = alias.upper()
        base = {key: "0" for key in metadata}
        base.update(metadata)
        base.setdefault('iso3code', alias_key)
        base.setdefault('country', _sanitize_country_field(base.get('country', alias_key)))
        lookup.setdefault(alias_key, base)

    return lookup


def parse_filename_metadata(path: Path) -> Tuple[str, str]:
    """Derive country code and report date from filenames like BRA_2025-07-17.txt."""
    stem = path.stem
    parts = stem.split("_", maxsplit=1)
    if len(parts) != 2:
        raise ValueError(f"Unexpected file name format for {path}")
    country_code, report_date = parts
    return country_code.upper(), report_date


def build_prompt(text_content: str) -> str:
    """Fill the extraction prompt template with the report text."""
    return EXTRACTION_PROMPT_TEMPLATE.format(text_content=text_content.strip())


def _active_labels(metadata: Dict[str, str], group: List[Tuple[str, str]]) -> List[str]:
    labels: List[str] = []
    for column, label in group:
        value = metadata.get(column, "") if metadata else ""
        if str(value).strip() == "1":
            labels.append(label)
    return labels


def build_header_lines(
    country_code: str,
    report_date: str,
    metadata: Optional[Dict[str, str]],
    extracted_iso_date: Optional[str] = None,
) -> List[str]:
    """Create header lines including metadata flags."""
    country_name = metadata.get("country", country_code) if metadata else country_code
    extracted = extracted_iso_date or datetime.utcnow().date().isoformat()
    lines = [
        f"=== {country_name.upper()} ===",
        f"Country Code: {country_code}",
        f"Report Date: {report_date}",
        f"Extracted: {extracted}",
    ]
    if metadata:
        for group_name, group_columns in FLAG_GROUPS.items():
            labels = _active_labels(metadata, group_columns)
            if labels:
                lines.append(f"{group_name}: {'; '.join(labels)}")
    lines.append("")
    return lines


def ensure_parent_dir(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def write_output_file(
    output_path: Path,
    country_code: str,
    report_date: str,
    extract_content: str,
    metadata: Optional[Dict[str, str]],
    extracted_iso_date: Optional[str] = None,
) -> None:
    """Save formatted extraction text with header."""
    header_lines = build_header_lines(
        country_code,
        report_date,
        metadata,
        extracted_iso_date=extracted_iso_date,
    )
    ensure_parent_dir(output_path)
    output_path.write_text("\n".join(header_lines) + extract_content.strip() + "\n", encoding="utf-8")


def append_log(
    log_path: Path,
    country_code: str,
    report_date: str,
    usage: Dict[str, int],
    status: str,
    request_id: str,
) -> None:
    """Append a log row with usage stats for an API call."""
    ensure_parent_dir(log_path)
    fieldnames = [
        "timestamp",
        "country_code",
        "report_date",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "status",
        "request_id",
    ]
    row = {
        "timestamp": datetime.utcnow().isoformat(),
        "country_code": country_code,
        "report_date": report_date,
        "prompt_tokens": usage.get("prompt_tokens", usage.get("input_tokens", "")),
        "completion_tokens": usage.get("completion_tokens", usage.get("output_tokens", "")),
        "total_tokens": usage.get("total_tokens", ""),
        "status": status,
        "request_id": request_id,
    }
    write_header = not log_path.exists()
    with log_path.open("a", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        writer.writerow(row)




