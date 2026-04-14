# Authenticated Browser Trial

This is a narrow standalone Playwright proof of concept for one authenticated PitchBook page workflow. It is intentionally separate from the main LP enrichment pipeline.

## Trial Shape

- One known target page URL, no discovery/search.
- No in-script login.
- You launch Chrome manually with a dedicated profile and pass authentication there first.
- The script attaches over Chrome remote debugging / CDP only after that.
- Extraction stays deterministic and narrow.
- No LLM logic is used.

## Extracted Fields

Current Phase 1 and Phase 2 extraction scope is 5 deterministic fields:

- `display_name`
- `entity_type`
- `institution_type`
- `about_or_summary`
- `last_direct_investment_date`
  - optional; `null` when no direct-investments table is present

Current Phase 1 selector strategy:

- `display_name`
  - from the page title prefix before ` - `
  - example: `Aerion Capital - Limited Partner Profile` -> `Aerion Capital`
- `entity_type`
  - parsed from the profile URL segment
  - example: `/profile/674295-76/limited-partner/profile` -> `Limited Partner`
- `institution_type`
  - parsed deterministically from the first high-signal summary sentence
  - example pattern: `is a single-family office based in ...`
- `about_or_summary`
  - from the main profile-description paragraph area
- `last_direct_investment_date`
  - from the first row of the table that contains the `Deal Date` header
  - intended to capture the most recent direct investment date when that table exists

## Dedicated Chrome Profile

Use a separate Chrome profile just for this trial. Do not use your everyday browser profile.

Suggested profile directory inside this repo:

- [trials/authenticated_browser/chrome-profile](C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/trials/authenticated_browser/chrome-profile)

That directory is ignored by git.

## Exact Chrome Launch Command

Close any existing Chrome window using that dedicated profile first, then launch Chrome with remote debugging enabled:

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" `
  --remote-debugging-port=9222 `
  --user-data-dir="C:\Users\tomas\Documents\4. Haas\1. School\2. Spring 2026\5. Haas Study - Third Sphere\lp_search_workflow\trials\authenticated_browser\chrome-profile"
```

If Chrome is installed elsewhere, adjust the executable path only.

## Manual Authentication Flow

1. Launch Chrome with the command above.
2. In that dedicated Chrome window, log into PitchBook manually.
3. Pass any Cloudflare or SSO flow there.
4. Open this exact target page and confirm it renders normally:
   - [PitchBook Limited Partner Profile](https://my.pitchbook.com/profile/674295-76/limited-partner/profile)
5. Leave that Chrome window open.
6. Run the Playwright attachment script from the repo root.

## Setup

From the repo root:

```powershell
pip install -r trials/authenticated_browser/requirements.txt
python -m playwright install chromium
Copy-Item trials/authenticated_browser/config.example.json trials/authenticated_browser/config.json
```

## Attach The Script

Run:

```powershell
python trials/authenticated_browser/playwright_trial.py --config trials/authenticated_browser/config.json
```

The script will:

1. connect to `http://127.0.0.1:9222`
2. attach to the existing Chrome session
3. navigate to the configured PitchBook target URL
4. run `is_authenticated(page)`
5. extract the configured deterministic fields
6. save artifacts

## How To Know Whether Auth Is Valid

Auth is considered valid when both are true:

1. the page URL is not redirected to a login/sign-in path
2. the configured authenticated selector is visible on the attached page

If auth is not valid, the script exits and writes a failure artifact bundle.

## Saved Artifacts

Each run writes a timestamped folder under:

- [trials/authenticated_browser/output](C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/trials/authenticated_browser/output)

Artifacts include:

- `result.json` on success
- `failure.json` on failure
- `page.png`
- `page.html`
- `auth_status.json`
- `auth_status.log`
- `trace.zip` if tracing is available in the attached context

## Notes

- This is a technical proof of concept, not production automation.
- The first run should be treated as a selector-validation pass.
- If one of the fields is empty, inspect `page.html` and `page.png` and tighten selectors in `config.json`.
- If tracing is unavailable for the attached context, the trial still succeeds and records that fact in the status log.
- `last_direct_investment_date` is optional by design and may be `null` on pages without that investments table.

## Phase 2 Search Trial

Phase 2 is now implemented as a separate script:

- [pitchbook_search_trial.py](C:/Users/tomas/Documents/4.%20Haas/1.%20School/2.%20Spring%202026/5.%20Haas%20Study%20-%20Third%20Sphere/lp_search_workflow/trials/authenticated_browser/pitchbook_search_trial.py)

The navigation flow is:

1. attach to the already-authenticated PitchBook browser
2. focus the main PitchBook search input
3. enter one entity name
4. wait for the autosuggest/results overlay
5. if autosuggest does not populate, send an explicit `Enter` submit and retry once
6. collect all visible candidate results from the autosuggest/results surface
7. prefer an exact normalized result-name match first, using a lighter normalization before any aggressive fallback
8. if no unique exact match exists, allow a unique near-match only when it is clearly singular
   - allowed examples are conservative cases such as parenthetical suffix differences or a single clear prefix-style variant
9. if the chosen candidate does not open by click, retry with keyboard selection for that same chosen row only
10. if there are multiple plausible exact or near-matches, stop and write failure artifacts with candidate results
11. open the selected result
12. verify:
   - auth is still valid
   - `display_name` reasonably matches the requested entity
   - the opened page type is expected
13. extract the deterministic fields
14. save JSON plus screenshot

Current trial selectors:

These are provisional POC selectors, not production-hardened selectors. They are intentionally narrow for the trial and may need revision if PitchBook changes the DOM.

- search input:
  - `#general-search-input`
- autosuggest container:
  - `[data-testid='dropdown']`
  - `[role='listbox']`
- candidate result links:
  - `[data-testid='dropdown'] [role='option']`
  - `[role='listbox'] [role='option']`
  - `[data-testid='page-result-card']`
  - `[data-testid='dropdown'] a[href*='/profile/']`
  - `[role='listbox'] a[href*='/profile/']`

The trial now supports two deterministic result surfaces:

- autosuggest option rows
- full search-results cards on `/gs/all`

It prefers clicking the autosuggest option row when present. On the full search-results page, it captures visible result cards and clicks the title button on the chosen card.

Candidate harvesting and matching:

- all visible autosuggest candidates are captured with:
  - visible text
  - href when available
- the full captured candidate list is written to success and failure artifacts for debugging
- matching is deterministic and conservative:
  - light normalized exact match first
  - aggressive normalized exact match only as fallback
  - one clearly dominant near-match only
  - otherwise fail closed

Run it like this:

```powershell
python trials/authenticated_browser/pitchbook_search_trial.py --config trials/authenticated_browser/config.json --entity-name "Aerion Capital"
```

Bounded waits used by the current Phase 2 trial:

- autosuggest/results wait:
  - `results_timeout_seconds` in config
  - current default: `8`
  - if no results appear from plain typing, the trial sends one explicit `Enter` submit and retries within the same bounded search step
- post-fill pause before reading results:
  - `post_fill_wait_milliseconds` in config
  - current default: `1200`
- navigation/open wait after result click:
  - `navigation_timeout_seconds` in config
  - current default: `8`
- post-click settle wait:
  - `post_click_wait_seconds` in config
  - current default: `3`

Failure behavior:

- if no search results appear within `results_timeout_seconds`, including the one explicit submit retry, the run fails and writes failure artifacts
- if multiple plausible exact or near-matches exist, the run fails and writes the candidate result list to `failure.json`
- if no safe deterministic match exists, the run fails and writes the full candidate result list to `failure.json`
- if post-click verification fails, the run fails and writes verification details to `failure.json`
- if the clicked result does not open within `navigation_timeout_seconds`, the run writes failure artifacts and stops
- if both click and keyboard fallback fail to open the chosen candidate, the run writes failure artifacts and stops

Post-click verification checks:

- `display_name` should reasonably match the requested entity name after normalization
- the final URL should still be a PitchBook profile page
- `entity_type` should be extractable so the page type is not treated as unknown
- auth should still be valid after the click

Ambiguity behavior:

- exact normalized name matches are preferred over near-matches
- lighter normalization is preferred before aggressive normalization so names with symbols, numbers, or parenthetical structure are not over-collapsed too early
- multiple exact matches fail closed
- multiple plausible near-matches also fail closed
- ambiguous runs save the candidate list in `failure.json` so the run can be reviewed without forcing extraction

The Phase 2 flow remains standalone and deterministic, with no LLM reasoning and no integration into the main enrichment pipeline.
