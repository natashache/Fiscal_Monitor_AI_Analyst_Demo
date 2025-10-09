# Fiscal Monitor AI Analyst

This workspace automates the pipeline for collecting IMF Article IV Staff Reports, extracting fiscal content with an LLM, aggregating it by cohort, and prompting models for analysis.

## 1. Prerequisites
- **Python 3.11** (tested version).
- **Install dependencies**:
  ```bash
  pip install --upgrade pip
  pip install -r requirements.txt
  ```
- **Install Chrome and ChromeDriver**:
  - Ensure Google Chrome is installed (version 140 assumed by default).
  - Download the matching driver into the repo:
    ```bash
    python download_chromedriver.py
    ```
    This saves `scripts/chromedriver.exe` for the scraper. If Chrome uses a different major version, adjust the script's URL or fetch the appropriate driver manually from [Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/).
- **Add API credentials**:
  - Create `.env` and set `TOGETHER_API_KEY=your_key_here`.

Generated folders such as `data/`, `results/`, and `logs/` are ignored by git; rerun the steps below to recreate outputs.

## 2. End-to-End Workflow

### 2.1 Download Article IV PDFs
```bash
python scripts/scrape_article_iv.py --start-date 2024-10-01 --end-date 2025-09-30 --output-dir data/pdfs
```
- Launches a headless Chrome session using the previously downloaded driver.
- Adjust lookback or supply `--country` / `--months` parameters as needed.

Example for the most recent 12 months:
```bash
python scripts/scrape_article_iv.py --months 12 --output-dir data/pdfs
```

### 2.2 Extract Text From PDFs
```bash
python scripts/extract_text.py --pdf-dir data/pdfs --output-dir data/extracted_text
```
- Uses `pdfplumber` to flatten text and tables per report.
- Logs to `logs/extraction_log.csv` (ignored by git).

### 2.3 Generate Fiscal Extracts With Together API
Two-stage batch flow:
1. **Create batch input & launch job**
   ```bash
   python scripts/upload_fiscal_batch.py \
       --text-dir data/extracted_text \
       --manifest-dir logs/batch_jobs \
       --description "Article IV fiscal extracts 2025"
   ```
   - Produces a JSONL request file plus a manifest (for example `batch_manifest_YYYYMMDD-HHMMSS.json`).
   - Requires `TOGETHER_API_KEY` in your `.env` file.
   - Optional filters: `--start-date YYYY-MM-DD` and `--end-date YYYY-MM-DD` limit which report files are included by their embedded report date (inclusive). Example:
     ```bash
     python scripts/upload_fiscal_batch.py \
         --text-dir data/extracted_text \
         --start-date 2024-10-01 \
         --end-date 2025-09-30
     ```
2. **Fetch outputs once the Together console shows `COMPLETED`**
   ```bash
   python scripts/fetch_fiscal_batch.py \
       --manifest logs/batch_jobs/batch_manifest_YYYYMMDD-HHMMSS.json
   ```
   - Downloads the batch output and writes fiscal extract files to `data/fiscal_extracts/`.
   - Automatically reconciles common country-name aliases (e.g., Principality of Andorra mapped to `AND`) and refreshes metadata headers.
   - Uses Together model `moonshotai/Kimi-K2-Instruct-0905` (Kimi K2) by default; override with `--model` if you prefer a different endpoint.

If a manifest is missing (older runs), rebuild it via:
```bash
python scripts/rebuild_manifest.py --batch-id <batch_id> \
    --requests-file logs/batch_jobs/<batch_input.jsonl> \
    --output logs/batch_jobs/batch_manifest_rebuilt.json
```

## 3. Dynamic Aggregation
`scripts/aggregate_countries.py` builds on-demand subsets using the metadata embedded in each extract header.

### 3.1 Supported Filters
- `--income AE|EMDE|EM|LIDC`
- `--region ASIA|EUR|LAC|MECA|SSA|CIS|NAMRC`
- `--export fuel_exporter|manufacturing|services|commodity_non_fuel|diversified`
- `--membership G7|G20`
- `--tourism yes|no` (maps to the services exporter flag)
- `--country-codes ISO3 ISO3 ...`
- `--report-date-after YYYY-MM-DD`
- `--report-date-before YYYY-MM-DD`
- `--title` for the banner inside the aggregated file
- `--summary` to print country count and date range without writing a file

### 3.2 Examples
```bash
# Emerging markets
python scripts/aggregate_countries.py \
    --income EM \
    --report-date-after 2024-10-01 \
    --report-date-before 2025-09-30 \
    --output data/aggregated/EM_2025.txt \
    --title "Emerging Markets 2025"

# Advanced economies
python scripts/aggregate_countries.py \
    --income AE \
    --report-date-after 2024-10-01 \
    --report-date-before 2025-09-30 \
    --output data/aggregated/AE_2025.txt \
    --title "Advanced Economies 2025"

# SSA fuel exporters for 2025
python scripts/aggregate_countries.py \
    --region SSA \
    --export fuel_exporter \
    --report-date-after 2024-10-01 \
    --report-date-before 2025-09-30 \
    --output data/aggregated/ssa_fuel_2025.txt \
    --title "SSA Fuel Exporters 2025"

# Sanity check only
python scripts/aggregate_countries.py --income EM --summary
```
Aggregated files list the contributing country extracts so you can trace every snippet.

## 4. Prompt Library
`prompts/fiscal_monitor_prompts.md` stores curated prompts for Fiscal Monitor-style questions (AEs, EMs, LIDCs, global risk scan, thematic risk scan, emerging themes). Each prompt enforces:
- **Grounding:** use only the supplied extracts; respond "Not covered in source" otherwise.
- **Exact citations:** cite country and report date for every fact or figure.
- **Structured answers:** match sections to the questions posed.
- **Source coverage:** finish with a bullet list detailing which extracts supported the answer.

Workflow: run the aggregator for the desired cohort, then add both the the aggregated `.txt` file and the chosen prompt into your model's chat UI. This manual approach makes it easy to test multiple providers without additional API plumbing, though it trades off automation and repeatability.

## 5. Context Length Considerations
- Large cohorts can exceed 60k–70k words (approximately 90k tokens). Need to choose a model with at least 200k context window.
- Performance typically degrades as context grows. Prefer smaller cohorts or multi-stage summarisation (for example, per region first, then combine those summaries) for global views.
- Use `--summary` to preview size before building the full aggregate.

## 6. Repository Notes
- `.gitignore` excludes `data/`, `results/`, `logs/`, virtualenv folders, and OS cruft. Generated artefacts are not tracked.

Future enhancements could wire API calls for end-to-end automation or add evaluation notebooks, but the current setup keeps the workflow flexible for exploration.
