# LP Enrichment Transfer Guide

This guide is for Third Sphere team members who need to run, understand, and review the LP enrichment workflow without working directly in the code. The technical README still exists for engineering detail; this file is the handoff and operations guide.

## What This Tool Does

The tool takes a spreadsheet of LP-related entities and enriches each row with structured research fields. It is designed for conservative triage, not perfect automation. When evidence is thin or ambiguous, the workflow marks the row for human review instead of overclaiming.

At a high level, the tool:

- Reads an input spreadsheet with at least `LP Name` and optionally `Domain`.
- Collects bounded public evidence from official websites, public search, LinkedIn-style sources, press, and news.
- Saves a reusable evidence file for each entity.
- Classifies each entity into a fixed research schema.
- Runs extra checks when the entity looks promising but important fields are missing.
- Optionally uses PitchBook as a second-pass source when manually authenticated browser access is available.
- Writes enriched fields, evidence links, rationale, confidence, and review flags back to an output spreadsheet.

The process is intentionally bounded. It does not scrape the whole internet, and it does not log into paid services automatically.

## How To Run It

The normal handoff path is the local browser interface. You do not need to type the full CLI command yourself.

### Windows

1. Open the project folder.
2. Open PowerShell in that folder.
3. Run:

```powershell
.\run_app.ps1
```

If PowerShell blocks the script, run this in the same PowerShell window and then retry:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\run_app.ps1
```

### Mac

1. Open Terminal in the project folder.
2. Run this once if needed:

```bash
chmod +x run_app.command
```

3. Launch the app:

```bash
./run_app.command
```

### In The Browser UI

1. Choose the config file, usually `config/fast_balanced_config.json`.
2. Confirm the input spreadsheet path.
3. Choose the output spreadsheet path.
4. Choose whether to run all rows, one row, a row range, or one exact entity name.
5. Choose run options such as refresh evidence, dry run, or debug artifacts.
6. Review the command preview.
7. Click **Run workflow**.
8. Watch the run output section while the process runs.
9. Review the output spreadsheet, evidence files, metrics, and logs.

For a first launch on a new machine, `config/transfer_sample_config.json` points only to committed sample input and disables live model/PitchBook calls. Use it for a quick smoke test before running real data.

```mermaid
flowchart TD
    A["Open project folder"] --> B["Launch the local browser UI"]
    B --> C["Choose config, input, output, and rows"]
    C --> D["Review command preview"]
    D --> E["Run workflow"]
    E --> F["Watch live run output"]
    F --> G["Review enriched spreadsheet"]
    G --> H["Check evidence, metrics, and logs when needed"]
```

## Inputs And Outputs

| Item | Where It Usually Lives | What It Means |
| --- | --- | --- |
| Input spreadsheet | `data/input/...` | The source list of entities to research. Must include `LP Name`; `Domain` is optional. |
| Config file | `config/fast_balanced_config.json` | Controls paths, models, evidence limits, QA mode, PitchBook settings, and run behavior. |
| Enriched output spreadsheet | `data/output/...` | The main result file for the team to review. |
| Evidence JSON files | `data/evidence/` | One reusable evidence bundle per entity. Useful for audit and reruns. |
| Run metrics | `data/output/run_metrics.csv` | Row-level runtime, cost estimate, success status, and notes. |
| PitchBook metrics | `data/output/pitchbook_metrics.csv` | PitchBook lookup status when the PitchBook stage is enabled. |
| Run logs | `logs/run-*.json` | Small summary files for each run. |
| Debug artifacts | `logs/debug/` | Optional detailed per-row JSON for troubleshooting. |

## API Key Setup

Live runs need a local `.env` file. This file is not committed to the repo because it contains secrets.

1. Copy `.env.example` to `.env`.
2. Replace the placeholder value:

```text
OPENAI_API_KEY=replace-with-your-openai-api-key
```

with the team's actual OpenAI API key.

3. For live runs, set:

```text
LP_ENRICHMENT_USE_MOCK_LLM=0
```

The browser UI shows whether it can find a non-placeholder `OPENAI_API_KEY`. Missing API key warnings do not block the run because mock/test configs can run without live model calls, but real enrichment runs need the key.

```mermaid
flowchart LR
    A["Input spreadsheet"] --> B["Run config"]
    B --> C["Evidence collection"]
    C --> D["Evidence JSON files"]
    D --> E["Classification and QA"]
    E --> F{"Optional PitchBook gate"}
    F -->|Not needed or unavailable| G["Final output fields"]
    F -->|Triggered and available| H["PitchBook evidence merge"]
    H --> G
    G --> I["Enriched spreadsheet"]
    G --> J["Metrics and logs"]
```

## Process Logic

The workflow processes the spreadsheet row by row. Each row is independent, so one failed row can be recorded and skipped when `continue_on_error` is enabled in the config.

For each row, the workflow follows this logic:

1. Load entity name, domain, and notes from the spreadsheet.
2. Resolve the likely official website.
3. Collect public evidence from the official site and bounded public search.
4. Save evidence to `data/evidence/`.
5. Classify the entity into the output schema.
6. If the row looks promising but has no named commitment evidence, run a small commitment probe.
7. In hybrid mode, escalate to deeper evidence collection only if a relevant row remains unresolved.
8. Run QA according to the config.
9. Optionally check PitchBook if the row is uncertain and important enough.
10. Write the final output values and review flags.

```mermaid
flowchart TD
    A["Start row"] --> B["Resolve website"]
    B --> C["Collect bounded public evidence"]
    C --> D["Save evidence JSON"]
    D --> E["Classify into fixed schema"]
    E --> F{"Promising row missing commitments?"}
    F -->|Yes| G["Run commitment probe"]
    F -->|No| H["Continue"]
    G --> H
    H --> I{"Relevant but unresolved in hybrid mode?"}
    I -->|Yes| J["Escalate evidence collection"]
    I -->|No| K["Run QA or skip by config"]
    J --> K
    K --> L{"Uncertain and priority row?"}
    L -->|Yes, if enabled| M["Try PitchBook second pass"]
    L -->|No| N["Build final output"]
    M --> N
    N --> O["Write spreadsheet, metrics, and logs"]
```

### Artifact Map

```mermaid
flowchart TD
    A["Project folder"] --> B["config/"]
    A --> C["data/input/"]
    A --> D["data/evidence/"]
    A --> E["data/output/"]
    A --> F["logs/"]
    A --> G["run_app.ps1 and run_app.command"]
    B --> B1["Run settings"]
    C --> C1["Source spreadsheet"]
    D --> D1["Per-entity evidence JSON"]
    E --> E1["Enriched spreadsheet and metrics CSVs"]
    F --> F1["Run summaries and optional debug artifacts"]
    G --> G1["Launch local browser UI"]
```

## How To Read The Results

The output spreadsheet is the main deliverable. The most important fields to review are:

| Field | How To Interpret It |
| --- | --- |
| `Entity Type` | The best-supported type of organization, such as family office, foundation, adviser, GP, or unclear. |
| `LP / Adviser Role` | Whether the entity appears to be a direct LP, adviser/gatekeeper, both, or not clear. |
| `Research Relevance` | Whether the entity is relevant for this research lens. |
| `Fund V Fit` | Whether the entity appears to fit the target fund context. This is not the same as general relevance. |
| `Specific LP Commitments Found` | Named fund commitments found in evidence, if any. This is not guaranteed to be exhaustive. |
| `Key Evidence / Rationale` | The short explanation for the classification. This should be read before trusting the row. |
| `AI Confidence` | High, medium, or low confidence based on evidence quality and consistency. |
| `Human Review Recommended` | `TRUE` means a person should review the row before relying on it. |
| `Review Notes` | The reason the row needs review, such as thin evidence or unclear role. |
| `Evidence File` | Path to the saved JSON evidence bundle for the row. |

Use this rule of thumb:

- `Human Review Recommended = FALSE` and medium/high confidence means the row is likely usable.
- `Human Review Recommended = TRUE` means the row should be checked by a person.
- Low confidence or many `Unclear` values usually means the public evidence was not strong enough.

## Common Run Choices

| UI Option | Use It When |
| --- | --- |
| `Config file` | You want to pick one of the saved configs in the project. Use `config/fast_balanced_config.json` for normal handoff runs. |
| `Config path override` | You have a custom config file not shown in the dropdown. Most users should leave this unchanged. |
| `process` | You want the full workflow and an enriched spreadsheet output. |
| `collect-evidence` | You only want to gather evidence JSON files, without classification or spreadsheet output. |
| `All rows` | You are ready to process the whole input spreadsheet. |
| `One row index` | You want a smoke test or to rerun one row. Row indexes are zero-based. |
| `Row range` | You want to process a pilot batch. |
| `Exact entity name` | You want to rerun one named entity exactly as it appears in the spreadsheet. |
| `Refresh evidence cache` | You want fresh evidence instead of reusing existing JSON files. |
| `Dry run` | You want to verify that the workflow starts without writing the enriched spreadsheet. |
| `Write debug artifacts` | You need detailed per-row JSON for audit or troubleshooting. |

A good first test is one row with `Dry run` enabled. A good second test is one row with a new output path such as `data/output/ui_smoke_test.csv`.

## When To Use PitchBook

PitchBook is optional. It is a second-pass source for rows that are uncertain and important enough. The workflow does not use PitchBook as the default first source.

PitchBook requires:

- `pitchbook.enabled` set to `true` in the selected config.
- A Chrome browser launched with remote debugging on port `9222`.
- A dedicated browser profile where the user has manually logged into PitchBook.
- The browser window left open while the workflow runs.

Typical Chrome paths:

| OS | Chrome Path |
| --- | --- |
| Windows | `C:\Program Files\Google\Chrome\Application\chrome.exe` |
| Mac | `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` |

The browser UI can check whether `http://127.0.0.1:9222/json/version` is reachable. It does not log in for the user and does not bypass SSO, MFA, or browser checks.

### Windows PitchBook Browser Launch

Close any Chrome window already using the dedicated PitchBook profile, then run a command shaped like this from PowerShell:

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" `
  --remote-debugging-port=9222 `
  --user-data-dir="C:\path\to\lp_search_workflow\trials\authenticated_browser\chrome-profile"
```

Then manually log into PitchBook in that Chrome window and leave it open while the workflow runs.

### Mac PitchBook Browser Launch

Close any Chrome window already using the dedicated PitchBook profile, then run a command shaped like this from Terminal:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir="$PWD/trials/authenticated_browser/chrome-profile"
```

Then manually log into PitchBook in that Chrome window and leave it open while the workflow runs.

## Do Not Transfer These Local Folders

These folders are machine-specific or generated during runs. Do not treat them as source files for handoff unless the team intentionally wants to share generated results.

| Path | Why |
| --- | --- |
| `.venv/` | Old local Python virtual environment; not portable. |
| `.venv-runner/` | Managed local environment created by the launchers. |
| `.uv-cache/` | Local dependency/runtime cache. |
| `logs/` | Generated run logs and debug files. |
| `data/evidence/` | Generated evidence cache. |
| `data/output/` | Generated enriched spreadsheets and metrics. |

The source repo should include the code, configs, docs, sample input, and launchers. Each operator can recreate local environments and outputs on their own machine.

## Troubleshooting

| Problem | What To Check |
| --- | --- |
| The launcher says `uv` is missing | Install `uv`, then rerun `run_app.ps1` or `run_app.command`. |
| PowerShell blocks the Windows launcher | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in the same PowerShell window. |
| Mac will not open the launcher | Run `chmod +x run_app.command`, then launch it again. |
| The UI opens but the workflow fails immediately | Confirm the input spreadsheet path exists and the config path is correct. |
| API key error | Create or update `.env` with `OPENAI_API_KEY=...`. |
| Old `.venv` causes confusion | The launchers use `.venv-runner` through `uv`; the old `.venv` should not be relied on for handoff use. |
| Output file is missing | Check whether `Dry run` was enabled or whether `collect-evidence` was selected. |
| PitchBook is skipped | Confirm PitchBook is enabled in config and the Chrome debugging endpoint is reachable. |
| A row failed but the batch continued | Check `Review Notes`, `data/output/run_metrics.csv`, and the row's evidence/error artifact. |

## Where To Go For More Detail

- Technical setup and CLI reference: [README.md](README.md)
- Detailed process evaluation and output-column definitions: [PROCESS_EVALUATION.md](PROCESS_EVALUATION.md)
- Smoke-test config for new machines: [config/transfer_sample_config.json](config/transfer_sample_config.json)
- Recommended transfer config: [config/fast_balanced_config.json](config/fast_balanced_config.json)
- More conservative sample config: [config/sample_config.json](config/sample_config.json)
- PitchBook browser trial details: [trials/authenticated_browser/README.md](trials/authenticated_browser/README.md)
