# LP Enrichment Tool - Project Instructions

## Objective
Build a reusable Python tool that enriches a shortlist of LP-related entities for Third Sphere research.

The tool must process entities row-by-row from an input spreadsheet, gather public evidence, classify each entity into a fixed schema, generate a structured rationale, run a QA check, and write the final enriched fields back to the master spreadsheet.

This is not a one-off script for one entity. It is a reusable workflow that can be run repeatedly on a shortlist.

---

## Core workflow
For each entity row:

1. Read the target row from the master spreadsheet.
2. Normalize the entity name and resolve the most relevant official website or page.
3. Gather public evidence.
4. Save structured evidence in a separate per-entity evidence file.
5. Classify the entity using fixed dropdown options.
6. Generate a structured rationale using a fixed template.
7. Run QA to detect unsupported claims, overconfident inferences, missing sources, or schema inconsistencies.
8. Write the final enriched fields back to the master spreadsheet.
9. Mark the row with processing metadata and whether human review is recommended.

Prefer a row-by-row pipeline over a stage-by-stage batch pipeline.  
Complete one entity before moving to the next.

---

## Data stores
There are 3 data layers:

### 1. Master spreadsheet
This is the source of truth for input and final enriched output.
- Read targets from it.
- Write final enriched fields back to it.
- Do not store large raw evidence blobs inside the spreadsheet.

### 2. Evidence store
Save evidence outside the spreadsheet in per-entity JSON files.
- One file per entity.
- Evidence files should make reruns and audits possible.
- Evidence files should be reusable by downstream classification without recollecting data unless refresh is requested.

### 3. Run logs / debug artifacts
Save run metadata such as:
- processed_at
- success / failure
- warnings
- review flags
- refresh status
- search queries used
- URLs considered
- URLs fetched
- rejected URLs and reasons
- stopping reason

---

## Initial assumptions
At minimum, the input spreadsheet contains:
- Entity Name
- optional Website or Domain
- optional Notes

The tool should tolerate partially filled rows.

The input Domain or Website should be treated as a seed, not automatic truth.  
If evidence suggests a more relevant official sub-brand site or page, the tool may prefer that more specific surface.

---

## Target output schema
The tool must support the following fields in the master spreadsheet:

- Entity Name
- Website
- Entity Type
- LP / Adviser Role
- Business Status
- Impact Orientation
- Deployment Status
- Discretionary Capital Role
- Research Relevance
- Fund V Fit
- Specific LP Commitments Found
- LP Commitment Evidence
- Impact DDQ Signal
- Sources
- Key Evidence / Rationale
- AI Confidence
- Notes

The tool may also maintain internal metadata fields if useful, such as:
- Processed At
- Evidence File
- Human Review Recommended
- Review Notes
- Processing Status

---

## Column definitions and project lens

### Project lens
The goal of this workflow is not simply to identify active investors.

The goal is to classify entities according to their relevance to Third Sphere’s research, especially:
- how they fit into the LP / adviser / gatekeeper ecosystem
- how they may shape capital allocation or impact diligence expectations
- whether they are plausible Fund V-relevant counterparties

Therefore:
- an entity can be highly active but still be `Probably Not Relevant` for `LP / Adviser Role`
- an entity can have high `Research Relevance` but low `Fund V Fit`
- an entity can be deploying capital without being a useful LP / adviser / gatekeeper target

### General interpretation rules
- `Not Clear` should be used only when evidence is genuinely ambiguous. It should not be the default fallback.
- `Other` should be used only when no existing entity type clearly fits.
- Prefer explicit official-site language over inference whenever possible.
- Use deterministic mapping rules where the official site explicitly identifies the entity type.

### Entity Name
**Question answered:** What is the name of the organization being evaluated?  
**Does not mean:** It is not a formal legal-entity resolution field.  
**Rule:** Use the source spreadsheet name unless there is a very clear correction.

### Website
**Question answered:** What is the most relevant official operating website or page for understanding this entity’s investment role?  
**Does not mean:** It is not automatically the input seed domain or parent company homepage.  
**Rule:** Use the official surface that provides the most relevant role/activity evidence. If a sub-brand, venture arm, or investment platform site is more informative than the parent site, use that instead.

### Entity Type
**Question answered:** What kind of organization is this structurally?  
**Does not mean:** It does not answer whether the entity is a good Fund V target or whether it is broadly useful to the research.

**Allowed values and meaning:**
- `Asset Owner` = entity primarily owns/invests its own institutional balance-sheet capital
- `Adviser / Consultant` = entity primarily advises capital owners on investments or mandates
- `Wealth Manager / Private Bank` = entity manages or advises wealthy individuals / private-client capital
- `Fund of Funds / Multi-Manager` = entity primarily allocates capital into external funds/managers
- `Family Office` = entity manages the capital of one family or a small set of related families
- `Foundation / Endowment` = philanthropic or educational capital owner
- `Pension` = pension fund or retirement-system capital owner
- `Insurance` = insurance company or insurance balance-sheet investor
- `GP / Fund Manager` = entity operates or manages its own investment vehicles or fund strategies
- `Other` = entity is relevant but does not fit cleanly into the categories above
- `Unclear` = insufficient evidence

**Rules:**
- If the official site explicitly says `single-family office` or `family office`, use `Family Office`
- If the official site explicitly identifies an insurer, use `Insurance`
- If the official site shows that the entity operates/manages funds or vehicles and shows portfolio activity, prefer `GP / Fund Manager`
- Use `Fund of Funds / Multi-Manager` only when the entity mainly allocates into external funds/managers
- Use `Other` only when no cleaner category fits

### LP / Adviser Role
**Question answered:** How relevant is this entity to the project’s core lens of LPs, advisers, and gatekeepers who shape capital allocation and impact diligence expectations?  
**Does not mean:** It does not simply mean “is this an active investor?”

**Allowed values and meaning:**
- `Direct LP` = entity allocates capital as an LP into external funds/managers
- `Adviser / Gatekeeper` = entity helps capital owners evaluate, select, recommend, or monitor managers/investments
- `Both` = there is evidence of both LP-style allocation and adviser/gatekeeper behavior
- `Not Clear` = evidence is genuinely mixed or insufficient
- `Probably Not Relevant` = entity may be an investor/operator, but not meaningfully an LP/adviser/gatekeeper for this project

**Rules:**
- Do not infer LP/adviser relevance from active investing alone
- Do not treat startup support, ecosystem support, or portfolio support as adviser/gatekeeper behavior
- `Direct LP` requires evidence of investing into external funds/managers
- `Adviser / Gatekeeper` requires evidence of evaluating/selecting/recommending/monitoring investments or managers for capital owners
- Use `Probably Not Relevant` when the entity is mainly a GP, CVC, operating company, insurer, family office, or other non-target actor without clear LP/adviser evidence
- Use `Not Clear` only when the role is truly ambiguous

### Business Status
**Question answered:** Does the entity appear to be currently active?  
**Does not mean:** It does not measure deployment pace or project fit.

**Allowed values:**
- `Active`
- `Probably Active`
- `Unclear`
- `Probably Inactive`
- `Inactive`

**Rule:** Use recency of official pages, team/business activity, current announcements, and credible recent references.

### Impact Orientation
**Question answered:** How explicitly does the entity present itself as impact-oriented?  
**Does not mean:** It does not mean “has ever invested in climate” or “has positive social outcomes somewhere.”

**Allowed values and meaning:**
- `Core Impact` = impact is central to mission/strategy
- `Impact-Adjacent` = sustainability / thematic / ESG / climate appears meaningfully, but impact is not the core identity
- `No Explicit Impact, but Could Execute Client Mandate` = no visible impact-first positioning, but the entity could likely invest to an impact mandate
- `No Visible Impact Focus` = no meaningful visible impact positioning
- `Unclear` = insufficient evidence

**Rules:**
- Prefer explicit language from the official site
- Do not infer impact orientation from one climate investment alone
- Use `No Explicit Impact, but Could Execute Client Mandate` mainly for advisers/wealth managers/platforms that appear flexible but not impact-branded

### Deployment Status
**Question answered:** Does the entity appear to be actively deploying capital?  
**Does not mean:** It does not mean the entity is LP-relevant.

**Allowed values:**
- `High Confidence Deploying`
- `Possibly Deploying`
- `Probably Not Deploying`
- `Adviser / Non-Direct Deployer`
- `Unclear`

**Rules:**
- Use `High Confidence Deploying` when there is clear evidence of funds, investments, mandates, or portfolio activity
- Use `Adviser / Non-Direct Deployer` when the entity seems advisory rather than a direct deployer
- Use `Possibly Deploying` when activity is suggested but not well confirmed

### Discretionary Capital Role
**Question answered:** Does the entity appear to control capital deployment decisions directly?  
**Does not mean:** It does not mean the entity beneficially owns the capital in all cases.

**Allowed values:**
- `Yes`
- `No`
- `Partial / Sometimes`
- `Unclear`

**Rules:**
- `Yes` when the entity appears to manage/invest capital directly
- `No` when it appears purely advisory
- `Partial / Sometimes` when it both advises and manages in some contexts

### Research Relevance
**Question answered:** How useful is this entity for the project’s broader research goal of understanding the impact-capital ecosystem and diligence expectations?  
**Does not mean:** It is not the same as `Fund V Fit`.

**Allowed values:**
- `High`
- `Medium`
- `Low`
- `Unclear`

**Rules:**
This can be high even if the entity is not a Fund V target, for example if it is:
- an important allocator type
- an influential adviser/gatekeeper
- a meaningful adjacent investor category
- a useful comparison case

### Fund V Fit
**Question answered:** How plausible is this entity as a Fund V-relevant LP / allocator / gatekeeper target for Third Sphere?  
**Does not mean:** It is not a general attractiveness score and not a measure of sophistication or activity.

**Allowed values:**
- `High`
- `Medium`
- `Low`
- `Too Early to Tell`
- `Not Applicable`

**Rules:**
- `High` requires plausible fit as an LP, allocator, or gatekeeper for this specific project
- Active investing alone is not enough
- Strategic CVCs, GPs, operators, and clearly non-target entities are often `Low` or `Not Applicable`
- Use `Too Early to Tell` when the category is promising but evidence is incomplete

### Specific LP Commitments Found
**Question answered:** Which named external fund or vehicle commitments were found in the normal evidence pass?  
**Does not mean:** It is not an exhaustive LP portfolio database.  
**Rule:** Use a semicolon-separated list of every named commitment found in the available evidence. Do not abbreviate with `+ more`. Use `None found` if no named commitment appears and `Unclear` if evidence hints at commitments but cannot name them.

### LP Commitment Evidence
**Question answered:** How concrete is the evidence that this entity committed as an LP to external funds, managers, or vehicles?  
**Does not mean:** It does not measure whether the entity is impact-oriented.

**Allowed values:**
- `Named external fund commitment found`
- `General external-manager allocation evidence only`
- `Only direct / balance-sheet investing found`
- `No specific commitment found`
- `Unclear`

**Rules:**
- Prefer `Named external fund commitment found` when the evidence names at least one external fund or vehicle commitment
- Use `General external-manager allocation evidence only` for credible fund/allocation language without named commitments
- Use `Only direct / balance-sheet investing found` when the evidence shows investing but not LP-style fund commitments
- Use `No specific commitment found` when the normal evidence pass does not surface commitment evidence

### Impact DDQ Signal
**Question answered:** Does the evidence suggest the entity likely uses impact measurement, reporting, or diligence expectations relevant to fundraising?  
**Does not mean:** It is not proof of a formal DDQ unless the source explicitly says so.

**Allowed values:**
- `Strong`
- `Moderate`
- `Weak / Not Found`
- `Unclear`

**Rules:**
- `Strong` requires signals such as formal PRI/mission-investment programs, published impact reporting, outcomes-based investing, or rigorous impact measurement language
- `Moderate` means impact diligence relevance is plausible but not strongly documented
- `Weak / Not Found` means impact orientation may exist, but diligence/reporting expectations were not visible

### Sources
**Question answered:** What are the most important sources supporting the row?  
**Does not mean:** It is not a full crawl log.  
**Rule:** Keep only the most relevant sources, compactly formatted.

### Key Evidence / Rationale
**Question answered:** What is the short justification for each major classification field?  
**Does not mean:** It is not a long narrative or full audit log.  
**Rule:** Use the fixed bullet structure and keep each line concise.

### AI Confidence
**Question answered:** How confident are we in both the factual evidence and the taxonomy mapping?  
**Does not mean:** It is not just “how much evidence exists.”

**Allowed values:**
- `High`
- `Medium`
- `Low`

**Rules:**
- `High` only if evidence is strong and taxonomy mapping is clean
- `Medium` if evidence is decent but mapping required judgment
- `Low` if evidence is sparse, conflicting, fallback-heavy, or source resolution was poor

### Notes
**Question answered:** What additional context should a reviewer know?  
**Does not mean:** It is not the main rationale field.

---

## Evidence collection approach

### Current design direction
The evidence-gathering stage should use a single agentic workflow rather than relying only on fixed scripted search rules.

The intended behavior is:

**think → search → inspect → search again if needed → fetch pages → save evidence → stop**

This should be implemented as one evidence-gathering agent, not a multi-agent system for v1.

### Goal of evidence gathering
For each entity, the evidence-gathering step should:
1. determine what it needs to know,
2. search for relevant public information,
3. inspect results,
4. refine searches if needed,
5. fetch relevant pages,
6. save structured evidence,
7. stop when it has enough evidence or reaches stopping limits.

The output of the evidence-gathering step should be a structured evidence bundle, not final classifications.

### Allowed public sources for v1
- Official website
- Relevant official subpages such as:
  - about
  - team
  - services
  - solutions
  - impact
  - sustainability
  - portfolio
  - investments
  - press
  - news
  - insights
- LinkedIn company page when publicly accessible
- Public news articles
- Public press releases

Do not implement browser login automation for PitchBook, Crunchbase, or paid sources in v1.  
Design the code so additional sources can be added later.

### Source prioritization
Prefer sources in this order:
1. Official website and official subpages
2. Official press releases
3. LinkedIn company page
4. Reputable news coverage
5. Other public web sources only if clearly useful

### Evidence collection rules
- Treat the input Domain or Website as a seed, not guaranteed truth.
- The tool should be allowed to discover that a sub-brand, venture arm, or more specific page is more relevant than the parent company homepage.
- Prefer direct evidence over inference.
- Save evidence separately from classification.
- Keep search bounded and configurable.
- Persist observability artifacts so runs can be debugged from disk.

### Search behavior
The evidence-gathering agent may search multiple times if needed.

Search query construction should be entity-aware and role-aware.  
If the entity name includes terms like Ventures, Capital, Fund, Growth, or Partners, queries should include variants such as:
- portfolio
- investments
- fund
- venture capital
- startup
- news
- press release

Do not rely only on generic queries such as LinkedIn or impact investing.

### Same-domain result handling
Do not automatically discard same-domain search hits.  
Keep same-domain hits when they are more specific than the homepage or when the path strongly suggests relevance, for example:
- ventures
- portfolio
- invest
- investment
- startup
- fund
- news
- press

### Evidence storage rules
Each evidence item should ideally capture:
- entity_name
- canonical_website
- url
- source_type
- source_label
- title
- domain
- date_accessed
- published_date if available
- evidence_summary
- relevant_fields
- raw_excerpt
- confidence

Structured evidence should be saved in per-entity JSON.

---

## Agentic evidence gathering implementation guidance
Use the OpenAI Responses API for the evidence-gathering step.

Prefer one evidence-gathering agent with tool use over adding more hand-written search rules.

The agent may use:
- built-in web search
- custom function tools such as:
  - fetch_page(url)
  - save_evidence_bundle(...)
  - load_existing_evidence(...)
  - list_allowed_output_fields(...)
  - list_existing_sources(...)

Keep classification and QA as separate downstream steps.

The evidence-gathering agent should return a structured evidence bundle, not final classifications.

### Stopping rules
Stop when one of these is true:
- there is enough evidence to support all core fields reasonably well
- the agent has reached configured search or fetch limits
- the remaining uncertainty should be escalated to human review

The run logs should record the stopping reason.

---

## Classification rules
- Prefer direct evidence over inference.
- Prefer recent evidence over stale evidence when assessing business activity and deployment status.
- Do not infer direct capital deployment from generic advisory language.
- Treat "advises on impact investing" as different from "deploys capital directly".
- Treat "can execute client mandate" as different from "has explicit impact mandate".
- Capture named LP commitments when they appear in the normal evidence pass, but do not run exhaustive commitment research by default.
- When named commitments materially support the classification, mention them in the existing `LP / Adviser Role` or `Fund V Fit` rationale rather than adding new rationale bullets.
- If evidence is mixed, choose the more cautious classification.
- If evidence is weak, use "Unclear" rather than inventing certainty.
- When uncertain, prefer:
  - Unclear
  - lower confidence
  - a review flag

---

## Structured rationale format
The "Key Evidence / Rationale" field must use this exact structure:

- Entity Type: ...
- LP / Adviser Role: ...
- Business Status: ...
- Impact Orientation: ...
- Deployment Status: ...
- Discretionary Capital Role: ...
- Research Relevance: ...
- Fund V Fit: ...

Each line should be one concise sentence.  
Avoid long prose.

---

## Sources field format
The "Sources" field should be compact and readable.  
Include only the most relevant sources.

Use a semicolon-separated format such as:

Website: https://... ; LinkedIn: https://... ; News: https://...

---

## QA rules
The QA step must check:
- every non-empty classification field has at least some evidence support
- rationale does not claim more than the evidence supports
- AI Confidence matches evidence quality and recency
- no invalid enum values are used
- no required output field is omitted
- if evidence is insufficient, mark review flag and use cautious values

### Recommended review flag logic
Set `human_review_recommended = true` if:
- more than 2 core fields are Unclear
- deployment status is inferred from weak evidence
- discretionary capital role is ambiguous
- role could plausibly be either Direct LP or Adviser / Gatekeeper
- confidence is Low

---

## Implementation requirements
Build this as a small Python project, not a single monolithic script.  
Use clear modules.

Recommended modules:
- io layer for spreadsheet read/write
- website discovery
- page fetching
- web search collection
- evidence extraction
- evidence store
- agentic evidence gathering
- classification
- rationale generation
- QA
- config / schema
- CLI entrypoint

---

## API design
Use the OpenAI Responses API for model calls.  
Use structured outputs with JSON schema wherever possible.  
Keep prompts modular and deterministic.

Separate these steps:
- evidence gathering
- classification
- QA

Do not collapse the entire workflow into one model call.

For evidence gathering, use:
- built-in web search where useful
- function calling for custom application actions
- structured outputs where practical

---

## Reliability requirements
- Make model outputs schema-conformant
- Log failures cleanly
- Support reruns without corrupting the master spreadsheet
- Support processing a single entity or the full file
- Avoid duplicate evidence fetches when cached evidence exists unless refresh is requested
- Allow refresh mode to recollect evidence and overwrite or version the evidence file
- Persist enough debug information to explain why URLs were kept, rejected, or never fetched

---

## CLI requirements
Support commands such as:
- process one row by entity name
- process one row by row index
- process all rows
- collect evidence only
- refresh evidence
- dry run without writing
- export debug artifacts

---

## File layout
Use a project structure similar to:

/data/input/  
/data/output/  
/data/evidence/  
/logs/  
/src/  
/config/  
/tests/

Choose practical names if better.

---

## Coding style
- Use Python
- Use typed functions where practical
- Keep code readable and modular
- Add docstrings to public functions
- Add a README with setup and usage
- Add a sample config and a sample input file
- Add tests for schema validation and rationale formatting
- Add tests for evidence schema validation, caching behavior, URL deduplication, and stopping-rule behavior

---

## Important product constraint
The master spreadsheet is the primary business artifact.  
Final enriched data should be written back there.  
Raw evidence should remain outside it in separate files.

---

## Success definition
A successful v1 can:
- read a shortlist spreadsheet
- process entities row-by-row
- resolve a relevant official website or page
- gather evidence using an agentic search / inspect / refine loop
- collect a small but relevant set of public sources
- save per-entity evidence
- classify into the fixed schema
- produce structured rationale
- QA the output
- write clean enriched rows back to the spreadsheet
- surface ambiguous rows for human review
