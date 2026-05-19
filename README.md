# LP Enrichment Tool v1

This repo now contains a row-by-row LP enrichment workflow aligned to `AGENTS.md`. It reads a master spreadsheet, stores per-entity evidence as JSON, classifies into the fixed schema, generates the required `Key Evidence / Rationale` block, optionally runs a QA pass depending on config, and writes enriched fields back to the spreadsheet.

The implementation starts with public-web evidence. It can optionally attach to a manually authenticated browser session for a narrow PitchBook stage, but it does not automate paid logins. The source layer is intentionally modular so additional collectors can be added later.

For non-technical transfer and operation instructions, see [TRANSFER_README.md](TRANSFER_README.md).

## Repo Structure

```text
config/
  enrichment_schema.json
  fast_balanced_config.json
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
    cli.py
    agentic_evidence.py
    classification.py
    commitment_probe.py
    config.py
    evidence_extraction.py
    evidence_pipeline.py
    evidence_store.py
    io_master.py
    llm.py
    metrics.py
    models.py
    page_fetcher.py
    pipeline.py
    pitchbook.py
    qa.py
    rationale.py
    schema.py
    utils.py
    web_search.py
    website_discovery.py
tests/
  test_commitment_fields.py
  test_commitment_probe.py
  test_evidence_cache.py
  test_evidence_schema.py
  test_fast_balanced_gates.py
  test_pitchbook.py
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
- Supports `scripted`, bounded `agentic`, and `hybrid` evidence modes.
- Captures lightweight LP commitment evidence in dedicated output columns.
- Runs a bounded commitment probe for promising rows with missing named commitments.
- Separates evidence collection from classification; classification reads the saved evidence bundle.
- Uses the OpenAI Responses API with JSON-schema structured outputs for classification, targeted commitment updates, and QA.
- Supports selective QA through `qa_mode` to reduce cost and latency on cleaner rows.
- Supports optional PitchBook enrichment through a gated attached-browser stage with run-level browser preflight.
- Falls back to a mock classification path for dry runs or when `OPENAI_API_KEY` is not set.
- Applies conservative review-flag logic when evidence is thin or ambiguous, while filtering stale notes that conflict with final commitment evidence.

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
- `evidence_mode`: `scripted`, `agentic`, or `hybrid`
- `qa_mode`: `always`, `review_only`, or `off`; `review_only` runs model QA only on riskier rows
- `continue_on_error`: when `true`, row-level failures are written to metrics/output and the batch continues
- `max_official_pages`: same-domain pages to fetch from the canonical site
- `max_search_results`: constrained public search hits to review
- `max_search_rounds`: bounded number of agentic search rounds
- `max_pages_fetched_total`: bounded total page fetches per entity in agentic mode
- `pricing_usd_per_1m_tokens`: optional per-model pricing assumptions used to estimate cost in the metrics CSV
- `commitment_probe.enabled`: turn on a small extra search pass when a promising row has no named commitments
- `commitment_probe.max_queries`: cap commitment-specific search queries per triggered row
- `commitment_probe.max_results_per_query`: cap search results reviewed per commitment query
- `commitment_probe.max_fetches`: cap extra page fetches from commitment-probe results
- `agentic_escalation.enabled`: in `hybrid` mode, allow full agentic collection only when the cheap pass leaves a relevant row unresolved
- `agentic_escalation.only_if_relevant`: avoid agentic escalation for rows that do not look relevant
- `pitchbook.enabled`: turn on the secondary PitchBook enrichment gate
- `pitchbook.preflight_enabled`: check the local browser endpoint once per run before attempting PitchBook row lookups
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

Recommended faster batch mode:

- Use [config/fast_balanced_config.json](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/config/fast_balanced_config.json) for larger runs.
- It uses `evidence_mode: "hybrid"` and `qa_mode: "review_only"`.
- It sets `continue_on_error: true` so one timeout does not stop the pilot batch.
- The cheap scripted pass runs first; full agentic evidence collection is reserved for relevant unresolved rows.
- The commitment probe still runs for promising rows with missing commitments.
- PitchBook preflight avoids repeated per-row failures when the browser endpoint is unavailable.
- If sites block requests or return too little readable text, the row may still rely on thinner evidence and should remain conservative.

Assumptions:

- The default pass is public-web only. PitchBook is optional and requires a manually authenticated browser session.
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

## How To Run The Flow

1. Install the project and runtime dependencies:

```powershell
pip install -e .
pip install openai openpyxl requests python-dotenv
```

2. Configure environment variables. Either set them in the shell or copy [.env.example](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/.env.example) to `.env` and fill in your values:

```powershell
$env:OPENAI_API_KEY = "your-api-key"
$env:LP_ENRICHMENT_MODEL = "gpt-4.1-mini"
$env:LP_ENRICHMENT_QA_MODEL = "gpt-4.1-mini"
$env:LP_ENRICHMENT_SEARCH_MODEL = "gpt-5.4-mini"
$env:LP_ENRICHMENT_EVIDENCE_MODEL = "gpt-4.1-mini"
```

3. Update [config/sample_config.json](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/config/sample_config.json) so the paths match the spreadsheet you want to process. At minimum, confirm:

- `input_path`
- `output_path`
- `evidence_dir`
- `log_dir`
- `metrics_path`

4. Run the full enrichment flow:

```powershell
python main.py process --config config/sample_config.json
```

This command reads the configured input spreadsheet, collects or reuses cached evidence, runs classification plus QA according to config, and writes the enriched spreadsheet to the configured `output_path`.

For faster public-web batches, use the balanced config:

```powershell
python main.py process --config config/fast_balanced_config.json
```

For a one-row smoke test with fresh evidence:

```powershell
python main.py process --config config/fast_balanced_config.json --row-index 369 --refresh-evidence --output data/output/fast_balanced_kresge.csv
```

5. Review the outputs:

- Enriched spreadsheet: `output_path` from the config
- Evidence cache: `evidence_dir` from the config
- Run logs: `log_dir` from the config
- Run metrics: [data/output/run_metrics.csv](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/data/output/run_metrics.csv)

If `continue_on_error` is enabled and a row fails, the row is still written to the output with `Human Review Recommended = TRUE`, `AI Confidence = Low`, a `Processing failed: ...` review note, and an error artifact under `evidence_dir`. The metrics CSV records `success = FALSE`, `stopping_reason = error`, runtime, token usage collected before the failure, and the error message.

Useful variants:

- Process one entity: `python main.py process --config config/sample_config.json --entity-name "North Star Family Office"`
- Process a slice of rows: `python main.py process --config config/sample_config.json --row-range 10:25`
- Refresh evidence instead of using cached JSON: `python main.py process --config config/sample_config.json --refresh-evidence`
- Collect evidence without writing spreadsheet output: `python main.py collect-evidence --config config/sample_config.json`
- Dry run with mock LLM mode: set `LP_ENRICHMENT_USE_MOCK_LLM=1`, then run `python main.py process --config config/sample_config.json --dry-run`

## Conditional PitchBook Stage

PitchBook is now treated as a secondary evidence source, not part of the default first pass.

Control flow:

```text
row
-> public evidence collection and normalization
-> public classification
-> targeted commitment probe if a promising row lacks named commitments
-> targeted commitment-field update if probe evidence was found
-> hybrid agentic escalation if a relevant row remains unresolved
-> model QA if required by qa_mode and row risk
-> uncertainty + priority gate
-> if enabled, preflight passes, and gated: PitchBook enrichment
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

PitchBook only runs when it is enabled, the browser preflight passes, the row is uncertain, and the row also crosses the configured priority threshold or belongs to a configured priority list.

The current PitchBook field set is intentionally narrow:

- `display_name`
- `entity_type`
- `institution_type`
- `about_or_summary`
- `last_direct_investment_date`

PitchBook evidence is merged into the entity evidence bundle with provenance preserved. It is allowed to refresh structural identity and activity fields, but it does not fully re-drive broader strategic fields like Fund V Fit or relationship priority by itself.

### Commitment Probe

The commitment probe is a cheap fallback for rows that look promising but still have `Specific LP Commitments Found` as `None found` or `Unclear` after the first classification. It does not replace the main evidence pass and does not try to build a complete LP portfolio.

When triggered, it runs a few commitment-specific public searches such as:

```text
"{Entity Name}" "committed" "Fund"
"{Entity Name}" "limited partner" "Fund"
"{Entity Name}" site:impactalpha.com "Fund"
```

It reviews only a small capped result set, fetches at most a few high-signal pages, appends useful commitment evidence to the evidence bundle, and runs a targeted commitment-field update instead of re-running full classification. In mock LLM mode, the probe is skipped to avoid accidental live search calls.

### Running The PitchBook Browser Endpoint

The PitchBook stage attaches to an already-open Chrome session over Chrome DevTools Protocol at `http://127.0.0.1:9222`. The pipeline does not log in for you. You must launch a dedicated Chrome profile, log into PitchBook manually, and leave that browser window open while the enrichment command runs.

1. Close any Chrome window already using the dedicated trial profile.

2. From PowerShell, launch Chrome with remote debugging enabled:

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" `
  --remote-debugging-port=9222 `
  --user-data-dir="C:\Users\tomas\Documents\4. Haas\1. School\2. Spring 2026\5. Haas Study - Third Sphere\lp_search_workflow\trials\authenticated_browser\chrome-profile"
```

If Chrome is installed somewhere else, change only the Chrome executable path. Keep the `--remote-debugging-port=9222` value unless you also update `trials/authenticated_browser/config.json`.

3. In that dedicated Chrome window, manually log into PitchBook and complete any SSO, MFA, or Cloudflare checks.

4. Open a known PitchBook profile page in that same window and confirm it renders normally:

```text
https://my.pitchbook.com/profile/674295-76/limited-partner/profile
```

5. Confirm the local browser endpoint is reachable:

```powershell
Invoke-RestMethod http://127.0.0.1:9222/json/version
```

This should return JSON with browser/websocket metadata. If it fails with `ECONNREFUSED` or a connection error, the pipeline cannot access PitchBook.

6. If you have not already created the trial config, run:

```powershell
Copy-Item trials/authenticated_browser/config.example.json trials/authenticated_browser/config.json
```

7. Validate the attached-browser search trial before running the full enrichment pipeline:

```powershell
uv run python trials/authenticated_browser/pitchbook_search_trial.py --config trials/authenticated_browser/config.json --entity-name "Aerion Capital"
```

The trial should write a success artifact under `trials/authenticated_browser/output`. If it writes a failure artifact, inspect the saved `failure.json`, `page.png`, and `page.html` before relying on PitchBook inside the main pipeline.

8. Make sure PitchBook is enabled in the config used by the pipeline:

```json
"pitchbook": {
  "enabled": true
}
```

9. Run the enrichment command while the authenticated Chrome window remains open:

```powershell
uv run python main.py process --config config/sample_config.json --row-index 369 --refresh-evidence --output data/output/commitment_smoke_test.csv
```

Common failure modes:

- `connect ECONNREFUSED 127.0.0.1:9222`: Chrome was not launched with `--remote-debugging-port=9222`, the window was closed, or another port is configured.
- Login/sign-in page appears in artifacts: the dedicated Chrome profile is not authenticated; log into PitchBook again in that same Chrome window.
- No safe candidate match: PitchBook search returned ambiguous or no results; review the candidate list in the failure artifact.
- Selector failures: PitchBook changed the page DOM; update `trials/authenticated_browser/config.json` or the trial selectors.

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
- commitment-column parsing, defaults, review-note cleanup, and rationale harmonization
- commitment-probe trigger and extraction behavior
- evidence schema validation
- evidence cache behavior
- fast-balanced QA and agentic-escalation gates
- PitchBook trigger, preflight, merge, and targeted-refresh behavior
- stopping-rule behavior
- URL deduplication
- exact `Key Evidence / Rationale` formatting

Run:

```powershell
python -m unittest discover -s tests
```

## Notes

- Use `config/fast_balanced_config.json` for faster public-web runs; use `config/sample_config.json` when you want the more conservative always-QA behavior.
- The code is structured so additional sources can be added by implementing new `EvidenceSource` classes and registering them in [src/lp_enrichment/pipeline.py](/C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/src/lp_enrichment/pipeline.py).
