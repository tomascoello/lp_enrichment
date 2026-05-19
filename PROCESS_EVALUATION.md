# LP Search Workflow: Fast Explanation and Detailed Evaluation

## Fast Explanation

This workflow takes a master list of LP entities, processes it row by row, and tries to turn weak public information into a structured research output.

At a high level, each row goes through this sequence:

1. Load one LP record from the spreadsheet.
2. Resolve the most likely official website.
3. Collect bounded evidence from the official site and a small set of public search results.
4. Save that evidence as a reusable JSON bundle.
5. Ask the model to classify the entity into a fixed schema.
6. If a promising row has no named commitments, run a small commitment probe and update only the commitment fields.
7. In hybrid mode, escalate to bounded agentic evidence collection only when a relevant row remains unresolved.
8. Run model QA according to `qa_mode`; the faster config runs QA only on riskier rows.
9. If the row is still uncertain and important enough, optionally trigger a secondary PitchBook lookup.
10. Refresh only the fields PitchBook can improve confidently.
11. Write final values, rationale, confidence, review flags, and source references back to the output spreadsheet.
12. Append logs and metrics for later audit.

In practical terms, the process is designed to be conservative. It does not try to scrape the whole internet. It collects a small, explainable evidence set, classifies against a fixed taxonomy, and marks rows for review when the evidence is thin, ambiguous, or structurally inconsistent.

For pilot batches, `continue_on_error` can be enabled. In that mode, a row-level timeout or API failure is recorded as a failed row in metrics and output, then the workflow continues to the next row.

## Detailed Evaluation

### 1. What the process is trying to do

The workflow is not just finding investors. It is trying to identify whether each entity is relevant to an LP-focused research lens, especially around LPs, advisers, gatekeepers, and adjacent allocators. That matters because many organizations look investor-like in public materials but are not actually useful targets for the project.

This means the pipeline is doing two jobs at once:

- evidence gathering
- taxonomy enforcement

The evidence layer tries to collect enough factual surface area to understand the entity. The classification layer then forces that evidence into a fixed set of output fields such as `Entity Type`, `LP / Adviser Role`, `Deployment Status`, `Research Relevance`, and `Fund V Fit`.

### 2. How the workflow runs end to end

The CLI entrypoint is `main.py`, which routes into `src/lp_enrichment/cli.py`. The main runtime path is:

- parse command and filters
- load config
- create `EnrichmentPipeline`
- select matching rows
- process each row independently

For each row, `EnrichmentPipeline.process_row()` does the following:

1. Collect evidence with `EvidenceCollector`.
2. Save the evidence bundle to disk.
3. Run a preliminary classification through `ResponsesClient.classify()`.
4. Run the commitment probe when the row is promising but lacks named commitments.
5. If probe evidence was found, run `ResponsesClient.extract_commitment_update()` instead of re-running full classification.
6. In `hybrid` mode, escalate to agentic collection only when a relevant row remains unresolved.
7. Run the QA model only when `qa_mode` requires it.
8. Evaluate whether the row is uncertain enough to justify PitchBook.
9. If PitchBook succeeds, merge the new evidence and refresh specific fields.
10. Apply deterministic post-classification rules and final review-note cleanup.
11. Build spreadsheet output values and human-review flags.
12. Write metrics and optional debug artifacts.

This structure is strong because it separates collection, judgment, QA, and output formatting. That separation makes the workflow easier to audit and easier to extend.

If a row raises an exception and `continue_on_error` is enabled, the pipeline writes:

- a metrics row with `success = FALSE`, `stopping_reason = error`, runtime, token usage captured before the failure, and the error message
- an output row marked `Human Review Recommended = TRUE` and `AI Confidence = Low`
- an error artifact in the evidence directory
- a PitchBook metrics row with `pitchbook_status = row_error`

That makes failed rows visible in the same cost/runtime analysis instead of silently disappearing or stopping the batch.

### 3. Evidence collection design

The evidence collector is the operational core of the pipeline.

In `scripted` mode, the process is deliberately bounded:

- if the row already has a website, use it as the starting point
- otherwise, run a constrained search to infer the likely canonical site
- fetch the homepage
- discover same-domain internal pages
- prioritize relevant official pages and skip obvious low-value pages
- run additional public search for LinkedIn, press, and news sources
- fetch a limited number of those pages
- fall back to search-hit summaries when page fetches fail
- deduplicate evidence and save it as one JSON file per entity

This is a good design for reliability. It avoids open-ended crawling, keeps runtime predictable, and creates a stable handoff artifact in the evidence JSON. That evidence file is important because it decouples collection from classification. If classification logic changes later, the team can often reuse cached evidence instead of recollecting everything.

The collector also maintains a trace, including:

- queries used
- URLs considered
- URLs fetched
- rejected URLs
- stopping reason
- review reasons

That trace is one of the strongest parts of the implementation because it makes the workflow inspectable instead of opaque.

The workflow also supports two additional evidence modes:

- `agentic`: uses the bounded retriever/interpreter loop directly for the row.
- `hybrid`: starts with the cheaper scripted collector, then escalates to agentic collection only when the row looks relevant but remains unresolved.

The recommended faster batch config uses `hybrid`. This preserves the cheaper first pass for easy rows while reserving slower model-guided evidence collection for rows where it can materially change the decision.

### 3.1 Commitment probe design

The commitment probe is a lightweight extra check for a specific failure mode: a row can look relevant, but the normal evidence pass may not surface named LP commitments.

When triggered, the probe runs a small capped set of commitment-specific public searches, such as:

- `"{Entity Name}" "committed" "Fund"`
- `"{Entity Name}" "limited partner" "Fund"`
- `"{Entity Name}" site:impactalpha.com "Fund"`

It reviews only a capped number of results and fetches only a few high-signal pages. If it finds useful evidence, it appends those records to the same evidence bundle and updates only these fields:

- `Specific LP Commitments Found`
- `LP Commitment Evidence`
- `Impact DDQ Signal`

This keeps cost lower than re-running full classification. It also avoids pretending the workflow has built a comprehensive commitment database. The field captures commitments found in the normal evidence path plus the lightweight probe; it is not guaranteed to be exhaustive.

### 4. Why the classification layer is more than a simple LLM call

The classification step is not fully free-form. The model is constrained by a JSON schema and a prompt that defines the taxonomy tightly. It is told, for example:

- not to infer LP status from generic advisory language
- not to call something fund-of-funds unless external-manager allocation is real
- to distinguish research relevance from Fund V fit
- to capture named LP commitments when evidence provides them
- to treat `Impact DDQ Signal` as a cautious signal, not proof of a formal DDQ
- to prefer cautious values when evidence is weak

That is a meaningful control improvement over unconstrained prompting. It reduces drift and makes outputs easier to compare across rows.

Still, the system does not trust the initial model decision completely. After classification, it applies local rule-based reconciliation in `classification.py`. Those rules can downgrade or correct outputs when the supporting evidence is too weak. Examples include:

- downgrading `Direct LP` if there is no real external-fund allocation evidence
- downgrading `Both` if the workflow cannot confirm both LP and gatekeeper roles from distinct URLs
- downgrading `High` Fund V fit if strong support is missing
- reconciling entity type from explicit official language
- lowering confidence when taxonomy mapping still required judgment
- harmonizing final rationale and review notes so stale "no commitment found" language is removed when the commitment probe later found named commitments

This hybrid design is one of the best parts of the process. The model provides flexible interpretation, while the deterministic rules protect against common overclaims.

### 5. QA and review logic

After classification, the workflow may run a separate QA model pass and then local review rules.

The QA behavior is controlled by `qa_mode`:

- `always`: run model QA for every processed row.
- `review_only`: run model QA only when the row has higher risk or higher value, such as low confidence, unresolved role, thin evidence, a commitment-probe update, or a PitchBook-driven classification change.
- `off`: skip model QA and rely on deterministic validation and review rules.

The QA step checks whether:

- fields are supported by evidence
- rationale overclaims
- confidence matches evidence quality
- caution is applied when evidence is thin

Then `apply_review_logic()` adds hard review triggers such as:

- low AI confidence
- too many `Unclear` values
- unresolved LP versus adviser role
- ambiguous discretionary-capital role
- thin evidence set
- failed source resolution
- fallback-only evidence
- failed PitchBook after trigger

This is a strong safeguard. The pipeline is clearly optimized for conservative triage rather than pretending every row can be resolved automatically.

The final `Review Notes` column is assembled after post-classification rules and targeted updates. Stale notes that conflict with final commitment evidence are filtered, and general positive rationale is kept in `Key Evidence / Rationale` rather than being repeated as review notes.

### 6. Conditional PitchBook stage

PitchBook is treated as a second-pass enrichment source, not as the default starting point.

Before a run attempts any row-level PitchBook lookup, the pipeline can perform a preflight check against the local Chrome DevTools endpoint. If the authenticated browser endpoint is unavailable, PitchBook is skipped cleanly for the run instead of failing row by row.

The pipeline triggers PitchBook only when all of these conditions are true:

- PitchBook is enabled in config
- the browser preflight passes, unless preflight is disabled
- the row is uncertain
- the row is important enough

Uncertainty is based on signals such as:

- no official website found
- multiple plausible matches
- generic entity name
- unclear role or entity type
- weak activity evidence
- model uncertainty
- important missing fields

Priority is based on signals such as:

- high or medium research relevance
- promising Fund V fit
- missing fields on a relevant row
- explicit priority lists in config

This gate is a good use of expensive or harder-to-operate data sources. It avoids spending PitchBook effort on rows that are already adequately resolved from public data.

The refresh logic is intentionally narrow. PitchBook can improve structural identity and activity fields, but it does not take over the whole classification. That is the right constraint. Otherwise the secondary source could silently rewrite the entire row and make provenance harder to reason about.

If PitchBook is not triggered or not attempted because preflight failed, the output should not include a generic PitchBook failure note. Failure notes are reserved for rows where a lookup was actually attempted and failed.

### 7. Main strengths of the process

- The pipeline is modular. Evidence collection, classification, QA, output building, and PitchBook handling are distinct layers.
- The evidence bundle is a durable artifact. That makes reruns and debugging much easier.
- The process is bounded. Search and page fetch behavior have explicit caps, which helps cost and runtime control.
- The fast-balanced mode reduces latency by using a cheap first pass, selective QA, targeted commitment updates, and PitchBook preflight.
- Batch pilots can continue past row-level failures while preserving failed-row metrics for cost and reliability analysis.
- The system is conservative by design. It prefers review flags over false certainty.
- The taxonomy is reinforced twice: once by prompt/schema constraints and again by deterministic reconciliation.
- Metrics and debug artifacts are first-class outputs, which is useful for pilot evaluation and later tuning.

### 8. Main weaknesses or operational risks

- Canonical website resolution is still fragile for generic names, holding companies, or organizations with multiple web surfaces.
- Public-web evidence can easily overrepresent marketing language and underrepresent real allocator structure.
- The supporting search layer is model-mediated, so search results may vary across runs even with the same row.
- The commitment probe is useful but incomplete by design; missing commitments should not be read as proof that no commitments exist.
- Classification quality is highly dependent on evidence quality. If official pages are sparse or poorly structured, later stages inherit that weakness.
- Some taxonomy judgments remain inherently subjective, especially around borderline LP, adviser, multi-manager, and GP cases.
- PitchBook adds useful precision, but only for a narrow field set, so major ambiguity can still remain after enrichment.

### 9. What this process is best suited for

This workflow is well suited for:

- first-pass enrichment of a large LP candidate list
- producing an auditable shortlist with evidence and rationale
- separating easy rows from ambiguous rows that need human review
- measuring cost, latency, and failure modes across a pilot batch
- preserving concrete named LP commitments when they are found without paying for a full commitment database workflow

It is less suited for:

- fully autonomous final decisions on ambiguous organizations
- deep entity resolution across complex parent-subsidiary structures
- comprehensive research that depends on authenticated or proprietary sources from the start

### 10. Bottom-line assessment

Overall, the process is well designed for a cautious research workflow. Its main strength is not that it always gets the right answer automatically. Its main strength is that it creates a controlled sequence for collecting evidence, forcing structured judgment, flagging uncertainty, and escalating only the rows that deserve more effort.

That makes it a good operational system for screening and prioritization. The main limitation is that the quality ceiling is still set by evidence availability and entity ambiguity, not just by model quality. In other words, the workflow is strongest as a disciplined decision-support pipeline, not as a fully self-sufficient truth engine.

## Output Columns and Possible Values

The output spreadsheet contains both fixed-schema columns and operational columns. The fixed-schema columns have controlled values. The operational columns are usually URLs, timestamps, file paths, or explanatory text.

### Entity Name

What it means:
The display name the workflow decided best represents the entity.

Possible values:
- Usually the input entity name
- Sometimes a reconciled display name if a better canonical name was found, including through PitchBook

### Website

What it means:
The most relevant official operating website or page for understanding the entity's investment role.

Possible values:
- A resolved canonical website URL
- A more specific operating surface such as a venture or investment subpage if that is more relevant than the root domain
- Blank if no reliable website could be resolved

### Entity Type

What it means:
The structural type of organization.

Possible values:
- `Asset Owner`
- `Adviser / Consultant`
- `Wealth Manager / Private Bank`
- `Fund of Funds / Multi-Manager`
- `Family Office`
- `Foundation / Endowment`
- `Pension`
- `Insurance`
- `GP / Fund Manager`
- `Other`
- `Unclear`

How to read it:
- `Asset Owner` means the entity primarily deploys or oversees its own institutional capital.
- `Adviser / Consultant` means the entity primarily advises capital owners.
- `Wealth Manager / Private Bank` means private-client or wealth-management oriented capital intermediation.
- `Fund of Funds / Multi-Manager` is only for real external-manager allocation models.
- `GP / Fund Manager` means the entity operates its own funds or vehicles and shows portfolio activity.
- `Other` means relevant but not cleanly captured by the taxonomy.
- `Unclear` means the workflow could not confidently resolve the type.

### LP / Adviser Role

What it means:
How the entity fits the project's LP / adviser / gatekeeper lens.

Possible values:
- `Direct LP`
- `Adviser / Gatekeeper`
- `Both`
- `Not Clear`
- `Probably Not Relevant`

How to read it:
- `Direct LP` means the evidence supports allocation into external funds or managers.
- `Adviser / Gatekeeper` means the entity appears to evaluate, select, recommend, or monitor investments or managers for capital owners.
- `Both` means the workflow found evidence for both roles.
- `Not Clear` means the role is still unresolved.
- `Probably Not Relevant` means the entity may invest or operate, but does not seem meaningfully relevant as an LP, adviser, or gatekeeper for this project.

### Business Status

What it means:
The apparent current operating status based on public evidence.

Possible values:
- `Active`
- `Probably Active`
- `Unclear`
- `Probably Inactive`
- `Inactive`

How to read it:
- `Active` means the workflow found reasonably strong evidence of current operation.
- `Probably Active` means the signals are positive but not fully conclusive.
- `Unclear` means status could not be confidently resolved.
- `Probably Inactive` and `Inactive` reflect increasingly strong signs that the entity is not actively operating.

### Impact Orientation

What it means:
How explicitly the entity appears to pursue impact-oriented investing or adjacent themes.

Possible values:
- `Core Impact`
- `Impact-Adjacent`
- `No Explicit Impact, but Could Execute Client Mandate`
- `No Visible Impact Focus`
- `Unclear`

How to read it:
- `Core Impact` means impact appears central to the entity's stated strategy.
- `Impact-Adjacent` means related themes are visible, but not a clear core impact mandate.
- `No Explicit Impact, but Could Execute Client Mandate` means the entity does not claim impact as a core identity, but could plausibly implement client-directed impact strategies.
- `No Visible Impact Focus` means public evidence does not suggest impact orientation.
- `Unclear` means the available evidence is too thin or mixed.

### Deployment Status

What it means:
Whether the entity appears to deploy capital directly, possibly deploy, or mainly advise.

Possible values:
- `High Confidence Deploying`
- `Possibly Deploying`
- `Probably Not Deploying`
- `Adviser / Non-Direct Deployer`
- `Unclear`

How to read it:
- `High Confidence Deploying` means the workflow found strong evidence of direct investing, capital allocation, fund operation, or portfolio activity.
- `Possibly Deploying` means deployment is plausible but not fully confirmed.
- `Probably Not Deploying` means direct deployment seems unlikely from the current evidence.
- `Adviser / Non-Direct Deployer` means the entity appears to advise rather than deploy its own capital directly.
- `Unclear` means the evidence does not resolve deployment status.

### Discretionary Capital Role

What it means:
Whether the entity appears to have real discretion over capital allocation decisions.

Possible values:
- `Yes`
- `No`
- `Partial / Sometimes`
- `Unclear`

How to read it:
- `Yes` means the entity likely has discretionary control over capital deployment.
- `No` means it appears advisory or execution-only.
- `Partial / Sometimes` means discretion exists in some mandates or situations, but not universally.
- `Unclear` means the workflow could not determine this confidently.

### Research Relevance

What it means:
How useful the entity is for the broader research objective, separate from direct Fund V fit.

Possible values:
- `High`
- `Medium`
- `Low`
- `Unclear`

How to read it:
- `High` means the entity is strongly useful to the broader research effort.
- `Medium` means it is useful but not central.
- `Low` means limited research value.
- `Unclear` means relevance could not be judged confidently from the available evidence.

### Fund V Fit

What it means:
How plausible the entity is as a target or relevant actor for the specific Fund V lens.

Possible values:
- `High`
- `Medium`
- `Low`
- `Too Early to Tell`
- `Not Applicable`

How to read it:
- `High` means the row looks plausibly relevant as an LP, allocator, or gatekeeper target.
- `Medium` means there is some plausible fit, but the case is weaker.
- `Low` means fit appears limited.
- `Too Early to Tell` means the evidence is not strong enough yet to make the call.
- `Not Applicable` means the Fund V lens does not meaningfully apply.

### Specific LP Commitments Found

What it means:
Named external fund or vehicle commitments found during the normal evidence pass or the lightweight commitment probe.

Possible values:
- A semicolon-separated list such as `ArcTern Ventures Fund III; 2150 Urban Tech Fund II`
- `None found`
- `Unclear`

How to read it:
This is a lightweight captured-evidence field, not an exhaustive LP portfolio database. It should preserve every concrete named commitment found in ordinary evidence collection or the probe, especially when the row is being recommended as relevant. It should not abbreviate found commitments with `+ more`.

### LP Commitment Evidence

What it means:
How concrete the evidence is that the entity has LP-style commitments to external funds, managers, or vehicles.

Possible values:
- `Named external fund commitment found`
- `General external-manager allocation evidence only`
- `Only direct / balance-sheet investing found`
- `No specific commitment found`
- `Unclear`

How to read it:
This is different from `Impact Orientation`. It measures the strength of commitment evidence, not whether the entity is impact-oriented.

### Impact DDQ Signal

What it means:
Whether the evidence suggests the entity likely uses impact measurement, reporting, or diligence expectations relevant to fundraising.

Possible values:
- `Strong`
- `Moderate`
- `Weak / Not Found`
- `Unclear`

How to read it:
This is a cautious signal inferred from available evidence. It is not proof of a formal DDQ unless a source explicitly says so.

### Sources

What it means:
The compact source list used to support the final row.

Possible values:
- A semicolon-separated set of source references such as `Website: https://...; LinkedIn: https://...; News: https://...`
- Blank in edge cases where no usable source list could be formed

How to read it:
This is a quick provenance field, not the full evidence bundle. It shows the most relevant selected sources behind the final output.

### Key Evidence / Rationale

What it means:
The final human-readable justification block.

Possible values:
- A formatted multi-line text block summarizing the rationale for the main classification fields

How to read it:
This is the row-level explanation layer. It is meant to make the structured outputs understandable without reopening the evidence JSON immediately. If a targeted commitment update changes the commitment evidence, the final rationale is harmonized so it does not keep stale "no commitment evidence" language.

### AI Confidence

What it means:
Confidence in both the factual evidence and the taxonomy mapping.

Possible values:
- `High`
- `Medium`
- `Low`

How to read it:
- `High` means both evidence and taxonomy fit were relatively clean.
- `Medium` means the result is usable but still involved some judgment or partial uncertainty.
- `Low` means evidence quality or taxonomy resolution was weak enough that review is likely warranted.

### Notes

What it means:
Pass-through notes from the input row.

Possible values:
- Whatever note text was already present on the source spreadsheet
- Blank if no input note was provided

### Processed At

What it means:
UTC timestamp for when the row was processed.

Possible values:
- ISO 8601 timestamp such as `2026-04-07T10:14:36.000000+00:00`

### Evidence File

What it means:
Path to the saved JSON evidence bundle for that row.

Possible values:
- A local file path pointing to the entity's evidence JSON

How to read it:
This is the main audit trail artifact if someone wants to inspect the exact collected evidence and trace.

### Human Review Recommended

What it means:
Whether the workflow thinks a person should review the row before trusting it.

Possible values:
- `TRUE`
- `FALSE`

How to read it:
- `TRUE` usually means thin evidence, ambiguity, unresolved taxonomy, failed source resolution, low confidence, or another conservative review trigger.
- `FALSE` means the row passed the workflow without triggering those review conditions.

### Review Notes

What it means:
The reasons the workflow thinks the row needs caution or review, plus selected deterministic reconciliation notes.

Possible values:
- A pipe-separated list of notes such as weak evidence, unresolved role, confidence downgrades, or source-resolution issues
- Blank if no extra caution notes were generated

How to read it:
This is the best quick diagnostic field for understanding why a row may still be uncertain even if the main columns are filled. It is assembled after final post-processing, so stale notes that conflict with final commitment evidence are filtered out.
