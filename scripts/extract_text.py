#!/usr/bin/env python3
"""Component 2: Extract text from Article IV staff report PDFs."""

import argparse
import csv
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

import pdfplumber

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - optional dependency fallback
    yaml = None


@dataclass
class ExtractionResult:
    pdf_path: Path
    output_path: Path
    title: Optional[str]
    status: str
    pages_processed: int
    message: Optional[str] = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract text from Article IV PDFs.")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"), help="Path to config file.")
    parser.add_argument("--pdf-dir", type=Path, help="Directory containing PDFs.")
    parser.add_argument("--output-dir", type=Path, help="Directory for extracted text files.")
    parser.add_argument("--log-file", type=Path, help="CSV log file to append results.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing text files.")
    parser.add_argument("--max-pages", type=int, help="Optional page limit per PDF (debugging).")
    parser.add_argument("--limit", type=int, help="Process at most N PDFs.")
    parser.add_argument(
        "--verbose", action="store_true", help="Enable debug logging output."
    )
    return parser.parse_args()


def load_config(path: Path) -> dict:
    if not path.exists():
        return {}
    if yaml is None:
        logging.warning("PyYAML not available; ignoring config file %s", path)
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def resolve_path(config: dict, section: str, key: str, default: Path) -> Path:
    try:
        value = config.get(section, {}).get(key)
    except AttributeError:
        value = None
    return Path(value) if value else default


def silence_pdfminer_warnings() -> None:
    for name in ("pdfminer", "pdfminer.layout", "pdfminer.pdfinterp"):
        logging.getLogger(name).setLevel(logging.ERROR)


def configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")
    silence_pdfminer_warnings()


def ensure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def iter_pdfs(pdf_dir: Path) -> Sequence[Path]:
    if not pdf_dir.exists():
        logging.error("PDF directory does not exist: %s", pdf_dir)
        return []
    return sorted(p for p in pdf_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")


def extract_metadata_title(pdf: pdfplumber.PDF) -> Optional[str]:
    metadata = getattr(pdf, "metadata", None) or {}
    for key in ("Title", "title"):
        raw = metadata.get(key)
        if raw:
            title = str(raw).strip()
            if title:
                return title
    return None


def extract_title_from_first_page(pdf: pdfplumber.PDF) -> Optional[str]:
    if not pdf.pages:
        return None
    first_page = pdf.pages[0]
    text = first_page.extract_text() or ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    for line in lines:
        if "staff report" in line.lower():
            return line
    return lines[0]


def detect_staff_report_title(pdf: pdfplumber.PDF) -> Optional[str]:
    title = extract_metadata_title(pdf)
    if title and "staff report" in title.lower():
        return title
    page_title = extract_title_from_first_page(pdf)
    if page_title and "staff report" in page_title.lower():
        return page_title
    return None


def clean_text_block(text: str) -> str:
    cleaned_lines = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if line:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def format_table(table: List[List[Optional[str]]]) -> str:
    rows: List[str] = []
    for row in table:
        if not row:
            continue
        cleaned = [" ".join((cell or "").split()) for cell in row]
        if any(cleaned):
            rows.append("\t".join(cleaned))
    return "\n".join(rows)


def extract_pdf_text(pdf_path: Path, *, max_pages: Optional[int] = None) -> Tuple[str, str, int]:
    with pdfplumber.open(pdf_path) as pdf:
        title = detect_staff_report_title(pdf)
        if not title:
            raise ValueError("Not identified as a staff report (title check failed).")
        total_pages = len(pdf.pages)
        page_limit = min(total_pages, max_pages) if max_pages else total_pages
        chunks: List[str] = []
        pages_processed = 0
        for idx, page in enumerate(pdf.pages[:page_limit], start=1):
            text = page.extract_text() or ""
            text_block = clean_text_block(text)
            table_blocks: List[str] = []
            try:
                tables = page.extract_tables() or []
            except Exception as err:  # pragma: no cover - pdfplumber internals
                logging.debug("Failed to extract tables on page %d (%s): %s", idx, pdf_path.name, err)
                tables = []
            for table in tables:
                table_text = format_table(table)
                if table_text:
                    table_blocks.append(table_text)
            blocks = [block for block in [text_block, *table_blocks] if block]
            if blocks:
                chunks.append(f"--- Page {idx} ---\n" + "\n\n".join(blocks))
                pages_processed += 1
        if not chunks:
            raise ValueError("No extractable text found in PDF.")
        return "\n\n".join(chunks), title, pages_processed


def derive_output_path(pdf_path: Path, output_dir: Path) -> Path:
    stem = pdf_path.stem
    suffix = "_ArticleIV"
    if stem.endswith(suffix):
        stem = stem[: -len(suffix)]
    return output_dir / f"{stem}.txt"


def write_text(output_path: Path, text: str, overwrite: bool) -> None:
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {output_path}")
    output_path.write_text(text, encoding="utf-8")


def append_log_row(log_path: Path, result: ExtractionResult) -> None:
    ensure_directory(log_path.parent)
    log_exists = log_path.exists()
    with log_path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        if not log_exists:
            writer.writerow(
                [
                    "timestamp",
                    "pdf_path",
                    "output_path",
                    "status",
                    "title",
                    "pages_processed",
                    "message",
                ]
            )
        writer.writerow(
            [
                datetime.utcnow().isoformat(),
                str(result.pdf_path),
                str(result.output_path),
                result.status,
                result.title or "",
                result.pages_processed,
                result.message or "",
            ]
        )


def process_pdf(
    pdf_path: Path,
    output_dir: Path,
    *,
    overwrite: bool,
    max_pages: Optional[int],
) -> ExtractionResult:
    output_path = derive_output_path(pdf_path, output_dir)
    try:
        text, title, pages_processed = extract_pdf_text(pdf_path, max_pages=max_pages)
        write_text(output_path, text, overwrite=overwrite)
        logging.info("Extracted %s -> %s", pdf_path.name, output_path.name)
        return ExtractionResult(
            pdf_path=pdf_path,
            output_path=output_path,
            title=title,
            status="success",
            pages_processed=pages_processed,
        )
    except FileExistsError as err:
        logging.warning("Skipping %s: %s", pdf_path.name, err)
        return ExtractionResult(
            pdf_path=pdf_path,
            output_path=output_path,
            title=None,
            status="skipped",
            pages_processed=0,
            message=str(err),
        )
    except ValueError as err:
        logging.info("Skipping %s: %s", pdf_path.name, err)
        return ExtractionResult(
            pdf_path=pdf_path,
            output_path=output_dir / pdf_path.with_suffix(".txt").name,
            title=None,
            status="filtered",
            pages_processed=0,
            message=str(err),
        )
    except Exception as err:  # pragma: no cover - safety net
        logging.exception("Failed to process %s", pdf_path.name)
        return ExtractionResult(
            pdf_path=pdf_path,
            output_path=output_dir / pdf_path.with_suffix(".txt").name,
            title=None,
            status="error",
            pages_processed=0,
            message=str(err),
        )


def summarize_results(results: Iterable[ExtractionResult]) -> None:
    summary = {"success": 0, "filtered": 0, "skipped": 0, "error": 0}
    for result in results:
        summary.setdefault(result.status, 0)
        summary[result.status] += 1
    logging.info(
        "Summary - success: %d, filtered: %d, skipped: %d, error: %d",
        summary.get("success", 0),
        summary.get("filtered", 0),
        summary.get("skipped", 0),
        summary.get("error", 0),
    )


def main() -> int:
    args = parse_args()
    configure_logging(args.verbose)

    config = load_config(args.config)
    default_pdf_dir = resolve_path(config, "paths", "pdfs", Path("./data/pdfs"))
    default_output_dir = resolve_path(config, "paths", "extracted_text", Path("./data/extracted_text"))
    default_log_file = Path("./logs/extraction_log.csv")

    pdf_dir = args.pdf_dir or default_pdf_dir
    output_dir = args.output_dir or default_output_dir
    log_file = args.log_file or resolve_path(config, "paths", "logs", Path("./logs")) / "extraction_log.csv"

    logging.debug("PDF directory: %s", pdf_dir)
    logging.debug("Output directory: %s", output_dir)
    logging.debug("Log file: %s", log_file)

    ensure_directory(output_dir)

    pdf_paths = iter_pdfs(pdf_dir)
    if not pdf_paths:
        logging.error("No PDF files found in %s", pdf_dir)
        return 2

    if args.limit is not None:
        pdf_paths = list(pdf_paths)[: args.limit]

    results: List[ExtractionResult] = []
    for idx, pdf_path in enumerate(pdf_paths, start=1):
        logging.debug("Processing (%d/%d): %s", idx, len(pdf_paths), pdf_path.name)
        result = process_pdf(
            pdf_path,
            output_dir,
            overwrite=args.overwrite,
            max_pages=args.max_pages,
        )
        append_log_row(log_file, result)
        results.append(result)

    summarize_results(results)
    return 0 if any(r.status == "success" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

