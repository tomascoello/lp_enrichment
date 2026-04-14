# LP Enrichment Tool v1

This repo now contains a row-by-row LP enrichment workflow aligned to `AGENTS.md`. It reads a master spreadsheet, stores per-entity evidence as JSON, classifies into the fixed schema, generates the required `Key Evidence / Rationale` block, runs a QA pass, and writes enriched fields back to the spreadsheet.

The implementation starts with public-web evidence only. v1 does not automate paid logins or authenticated scraping. The source layer is intentionally modular so additional collectors can be added later.

## Proposed Repo Structure

```text
config/
  enrichment_schema.json
  sample_config.json
data/
  input/
    sample_master.csv
  output/
    sample_master_enriched.csv
  sample_evidence/
    north-star-family-office.json
src/
  lp_enrichment/
    AGENTS.md
    __init__.py
    classification.py
    cli.py
    agentic_evidence.py
    config.py
    evidence_extraction.py
    evidence_pipeline.py
    evidence_store.py
    io_master.py
    llm.py
    models.py
    page_fetcher.py
    pipeline.py
    qa.py
    rationale.py
    schema.py
    utils.py
    web_search.py
    website_discovery.py
tests/
  test_evidence_cache.py
  test_evidence_schema.py
  test_rationale.py
  test_schema_validation.py
  test_url_dedup.py
logs/
main.py
```

## What It Does

- Processes the master spreadsheet row by row.
- Supports CSV now and XLSX when `openpyxl` is installed.
- Caches evidence in one JSON file per entity under `data/evidence/`.
- Resolves a canonical website from `Domain` or constrained search when `Domain` is blank.
- Fetches live official-site evidence by discovering relevant same-domain pages.
- Uses the OpenAI Responses API web search tool to find a small number of LinkedIn, press, and news sources.
- Supports both `scripted` and bounded `agentic` evidence modes.
- Separates evidence collection from classification; classification reads the saved evidence bundle.
- Uses the OpenAI Responses API with JSON-schema structured outputs for classification and QA.
- Falls back to a mock classification path for dry runs or when `OPENAI_API_KEY` is not set.
- Applies conservative review-flag logic when evidence is thin or ambiguous.

## Environment

Recommended: Python 3.11+

Install:

```powershell
pip install -e .
pip install openai openpyxl requests python-dotenv
```

Environment variables:

```powershell
$env:OPENAI_API_KEY = "your-api-key"
$env:LP_ENRICHMENT_MODEL = "gpt-4.1-mini"
$env:LP_ENRICHMENT_QA_MODEL = "gpt-4.1-mini"
$env:LP_ENRICHMENT_SEARCH_MODEL = "gpt-5.4-mini"
$env:LP_ENRICHMENT_EVIDENCE_MODEL = "gpt-4.1-mini"
```

## Authenticated Browser Trial

A narrow Playwright proof of concept lives in [trials/authenticated_browser/README.md](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/trials/authenticated_browser/README.md). It remains intentionally separate from the main enrichment pipeline and is now used as the execution path for the conditional PitchBook stage described below.

You can also copy [.env.example](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/.env.example) to `.env`. The CLI loads `.env` automatically when `python-dotenv` is installed.

Optional mock mode:

```powershell
$env:LP_ENRICHMENT_USE_MOCK_LLM = "1"
```

## Config

The tool loads JSON config from [config/sample_config.json](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/config/sample_config.json).

Key settings:

- `input_path`: master spreadsheet path
- `output_path`: enriched spreadsheet path
- `evidence_dir`: cache directory for per-entity JSON
- `log_dir`: run logs
- `metrics_path`: append-only CSV for per-row cost/performance metrics
- `debug_dir`: optional structured debug artifacts
- `model` and `qa_model`: Responses API models
- `search_model`: Responses API model used for the web search tool
- `evidence_model`: Responses API model used by the bounded agentic evidence collector
- `evidence_mode`: `scripted` or `agentic`
- `max_official_pages`: same-domain pages to fetch from the canonical site
- `max_search_results`: constrained public search hits to review
- `max_search_rounds`: bounded number of agentic search rounds
- `max_pages_fetched_total`: bounded total page fetches per entity in agentic mode
- `pricing_usd_per_1m_tokens`: optional per-model pricing assumptions used to estimate cost in the metrics CSV
- `pitchbook.enabled`: turn on the secondary PitchBook enrichment gate
- `pitchbook.metrics_path`: append-only metrics CSV for the PitchBook stage
- `pitchbook.script_path`: standalone attached-browser search trial script
- `pitchbook.config_path`: config for the standalone PitchBook trial
- `pitchbook.priority_threshold`: minimum score for the priority gate

Expected input columns:

- `LP Name` (required)
- `Domain` (optional)

`Notes` is not required on input. The tool will still populate the output `Notes` column if that field exists downstream.

Current live evidence behavior:

- If `Domain` is present, it is normalized and treated as the starting canonical website.
- If `Domain` is blank, constrained public search is used to infer a likely canonical website.
- The tool fetches the homepage, discovers same-domain links, prioritizes relevant pages, and skips obvious legal/privacy pages.
- It then runs OpenAI Responses API web search for a few LinkedIn, press, and news results.
- Structured evidence is written to one JSON file per entity before classification runs.
- Evidence JSON now also stores a trace with queries used, URLs considered, URLs fetched, rejected URLs, and a stopping reason.
- If sites block requests or return too little readable text, the row may still rely on thinner evidence and should remain conservative.

Assumptions:

- Public-only v1 means no login automation and no paid databases.
- Search stays intentionally small and bounded rather than broad crawling.
- Evidence JSON is the handoff boundary between collection and classification.
- The output `Website` field should contain the resolved canonical website when available.
- `scripted` mode preserves the existing deterministic collector behavior.
- `agentic` mode runs a bounded single-agent search/fetch loop and is intended as the next evolution, not a rewrite of classification or QA.

Tradeoffs and limitations of using OpenAI web search in this pipeline:

- It is more maintainable than scraping a public search engine HTML page.
- It adds OpenAI tool-call cost and usually higher latency than a local parser.
- Result selection is model-mediated, so exact rankings can vary across runs.
- The search output is still only a discovery layer; the pipeline should keep fetching the underlying pages and saving structured evidence separately.
- Availability depends on the selected Responses model supporting the web search tool.

## Conditional PitchBook Stage

PitchBook is now treated as a secondary evidence source, not part of the default first pass.

Control flow:

```text
row
-> public evidence collection
-> public normalization / candidate resolution
-> public classification + preliminary score
-> uncertainty + priority gate
-> if gated: PitchBook enrichment
-> merge evidence with provenance preserved
-> targeted field refresh
-> final score / recommendation
-> output + review flags
```

The gate uses both rule-based and model-based signals. Typical triggers include:

- no official website found
- multiple plausible website/entity matches
- generic entity name
- institutional role remains unclear
- allocator / adviser / FoF / operator distinction remains unclear
- no recent activity signal found
- key structural fields remain missing on a relevant row
- low-confidence or review-recommended public classification

PitchBook only runs when the row is uncertain and also crosses the configured priority threshold or belongs to a configured priority list.

The current PitchBook field set is intentionally narrow:

- `display_name`
- `entity_type`
- `institution_type`
- `about_or_summary`
- `last_direct_investment_date`

PitchBook evidence is merged into the entity evidence bundle with provenance preserved. It is allowed to refresh structural identity and activity fields, but it does not fully re-drive broader strategic fields like Fund V Fit or relationship priority by itself.

## CLI Usage

Process all rows:

```powershell
python main.py process --config config/sample_config.json
```

Collect evidence only:

```powershell
python main.py collect-evidence --config config/sample_config.json
```

Process one row by entity name:

```powershell
python main.py process --config config/sample_config.json --entity-name "North Star Family Office"
```

Process one row by zero-based index:

```powershell
python main.py process --config config/sample_config.json --row-index 0
```

Process an inclusive row range:

```powershell
python main.py process --config config/sample_config.json --row-range 10:25
```

Or with explicit start/end flags:

```powershell
python main.py collect-evidence --config config/sample_config.json --row-start 10 --row-end 25
```

Dry run without writing the master spreadsheet:

```powershell
python main.py process --config config/sample_config.json --dry-run
```

Refresh cached evidence:

```powershell
python main.py process --config config/sample_config.json --refresh-evidence
```

Write debug artifacts:

```powershell
python main.py process --config config/sample_config.json --debug-dir logs/debug
```

Run metrics are appended to [data/output/run_metrics.csv](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/data/output/run_metrics.csv) by default. This is separate from the enriched spreadsheet and is intended for batch cost/performance analysis.

When the PitchBook stage is enabled, additional per-row lookup metrics are appended to [data/output/pitchbook_metrics.csv](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/data/output/pitchbook_metrics.csv).

Example pilot batch:

```powershell
python main.py process --config config/sample_config.json --row-range 0:9 --refresh-evidence --debug-dir logs/debug
```

To enable PitchBook for the pilot, set `"pitchbook": { "enabled": true }` in the config first and make sure the attached-browser PitchBook trial is already working from [trials/authenticated_browser/README.md](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/trials/authenticated_browser/README.md).

## Sample Data

- Sample input spreadsheet: [data/input/sample_master.csv](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/data/input/sample_master.csv)
- Sample evidence file: [data/sample_evidence/north-star-family-office.json](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/data/sample_evidence/north-star-family-office.json)
- Example enriched output: [data/output/sample_master_enriched.csv](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/data/output/sample_master_enriched.csv)

The sample evidence file remains as a reference artifact, but the live evidence pipeline now collects from the website and constrained public search.

## Tests

The test suite covers:

- enum/schema validation
- evidence schema validation
- evidence cache behavior
- stopping-rule behavior
- URL deduplication
- exact `Key Evidence / Rationale` formatting

Run:

```powershell
python -m unittest discover -s tests
```

## Notes

- The current shell environment for this thread does not have a working Python interpreter, so runtime verification is blocked here.
- The code is structured so additional sources can be added by implementing new `EvidenceSource` classes and registering them in [src/lp_enrichment/pipeline.py](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/src/lp_enrichment/pipeline.py).
