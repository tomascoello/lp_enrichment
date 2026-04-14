from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    from playwright.sync_api import Browser, BrowserContext, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "Playwright is not installed. Run `pip install -r trials/authenticated_browser/requirements.txt` "
        "and `python -m playwright install chromium`."
    ) from exc

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from selectors import extract_field, normalize_text  # noqa: E402


class SearchAmbiguityError(RuntimeError):
    def __init__(self, message: str, candidates: list[dict[str, str]]) -> None:
        super().__init__(message)
        self.candidates = candidates


class VerificationError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.details = details


class SearchResultsTimeoutError(RuntimeError):
    pass


class NavigationOpenTimeoutError(RuntimeError):
    pass


class NoCandidatesFoundError(RuntimeError):
    def __init__(self, message: str, candidates: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.candidates = candidates or []


class NoSafeMatchError(RuntimeError):
    def __init__(self, message: str, candidates: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.candidates = candidates or []


class CandidateOpenError(RuntimeError):
    def __init__(self, message: str, candidates: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.candidates = candidates or []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Attached-browser PitchBook search and extract trial.")
    parser.add_argument(
        "--config",
        default=str(SCRIPT_DIR / "config.json"),
        help="Path to the trial config JSON. Default: trials/authenticated_browser/config.json",
    )
    parser.add_argument(
        "--entity-name",
        required=True,
        help="Entity name to search inside PitchBook.",
    )
    return parser.parse_args()


def load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        raise SystemExit(
            f"Config file not found: {config_path}\n"
            "Copy trials/authenticated_browser/config.example.json to config.json and edit it first."
        )
    return json.loads(config_path.read_text(encoding="utf-8"))


def resolve_path(value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def is_authenticated(page: Page, auth_config: dict[str, Any]) -> bool:
    current_url = page.url.lower()
    for fragment in auth_config.get("unauthenticated_url_substrings", []):
        if fragment.lower() in current_url:
            return False

    selector = str(auth_config.get("authenticated_selector", "")).strip()
    if not selector:
        return False

    try:
        return page.locator(selector).first.is_visible(timeout=800)
    except Exception:
        return False


def choose_context(browser: Browser) -> BrowserContext:
    if browser.contexts:
        return browser.contexts[0]
    return browser.new_context()


def choose_page(context: BrowserContext, target_host: str) -> Page:
    scored_pages: list[tuple[int, Page]] = []
    for page in context.pages:
        current = urlparse(page.url or "")
        score = 0
        if current.netloc.lower() == target_host:
            score += 20
        if "/profile/" in current.path.lower():
            score += 10
        if "/login" in current.path.lower():
            score -= 50
        scored_pages.append((score, page))

    if scored_pages:
        scored_pages.sort(key=lambda item: item[0], reverse=True)
        return scored_pages[0][1]

    return context.new_page()


def wait_for_authenticated(page: Page, auth_config: dict[str, Any], timeout_seconds: int) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if is_authenticated(page, auth_config):
            return True
        page.wait_for_timeout(500)
    return is_authenticated(page, auth_config)


def start_trace_if_possible(context: BrowserContext) -> tuple[bool, str]:
    try:
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
        return True, "trace_started"
    except Exception as exc:
        return False, f"trace_unavailable:{type(exc).__name__}"


def stop_trace_if_started(context: BrowserContext, run_dir: Path, trace_started: bool) -> str | None:
    if not trace_started:
        return None
    trace_path = run_dir / "trace.zip"
    try:
        context.tracing.stop(path=str(trace_path))
        return str(trace_path.resolve())
    except Exception:
        return None


def write_status_log(run_dir: Path, payload: dict[str, Any]) -> None:
    (run_dir / "auth_status.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"{key}: {value}" for key, value in payload.items()]
    (run_dir / "auth_status.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def extract_fields(page: Page, fields: list[dict[str, Any]]) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for field in fields:
        values[str(field["name"])] = extract_field(page, field)
    return values


def normalize_name_light(value: str) -> str:
    text = normalize_text(value).casefold()
    filtered = []
    for ch in text:
        if ch.isalnum() or ch in {" ", "&", "+", "-", "(", ")"}:
            filtered.append(ch)
    return " ".join("".join(filtered).split())


def normalize_name_aggressive(value: str) -> str:
    return "".join(ch for ch in normalize_text(value).casefold() if ch.isalnum())


def strip_parenthetical_suffix(value: str) -> str:
    text = normalize_name_light(value)
    if text.endswith(")") and "(" in text:
        text = text[: text.rfind("(")].strip()
    return text


def names_reasonably_match(requested: str, actual: str) -> bool:
    requested_light = normalize_name_light(requested)
    actual_light = normalize_name_light(actual)
    if not requested_light or not actual_light:
        return False
    if requested_light == actual_light:
        return True

    requested_base = strip_parenthetical_suffix(requested)
    actual_base = strip_parenthetical_suffix(actual)
    if requested_base and actual_base and requested_base == actual_base:
        return True

    requested_aggressive = normalize_name_aggressive(requested)
    actual_aggressive = normalize_name_aggressive(actual)
    return bool(requested_aggressive) and requested_aggressive == actual_aggressive


def open_pitchbook_home(page: Page, config: dict[str, Any]) -> None:
    timeout_ms = int(config.get("page_load_timeout_seconds", 30)) * 1000
    target_url = str(config["target_url"])
    parsed = urlparse(target_url)
    home_url = f"{parsed.scheme}://{parsed.netloc}/"
    if not page.url or urlparse(page.url).netloc.lower() != parsed.netloc.lower():
        page.goto(home_url, wait_until="domcontentloaded", timeout=timeout_ms)
    page.wait_for_timeout(int(config.get("post_attach_wait_seconds", 2)) * 1000)


def search_entity(page: Page, config: dict[str, Any], entity_name: str) -> tuple[str, str, list[dict[str, str]]]:
    search_config = dict(config.get("search", {}))
    input_selector = str(search_config.get("input_selector", "#general-search-input"))
    timeout_ms = int(search_config.get("results_timeout_seconds", 8)) * 1000
    result_selectors = list(search_config.get("result_link_selectors", []))
    if not result_selectors:
        raise RuntimeError("No search result selectors configured.")

    search_input = page.locator(input_selector).first
    search_input.wait_for(state="visible", timeout=timeout_ms)
    search_input.click()
    try:
        search_input.fill("")
    except Exception:
        search_input.press("Control+A")
        search_input.press("Backspace")
    search_input.fill(entity_name)
    page.wait_for_timeout(int(search_config.get("post_fill_wait_milliseconds", 1200)))

    candidates = find_result_candidates(page, result_selectors, timeout_ms)
    if not candidates:
        candidates = submit_search_and_retry(page, search_input, result_selectors, search_config, timeout_ms)
    if not candidates:
        raise SearchResultsTimeoutError(
            f"No PitchBook search results appeared for '{entity_name}' within "
            f"{int(search_config.get('results_timeout_seconds', 8))} seconds, even after explicit submit."
        )

    selected_candidate = choose_best_candidate(candidates, entity_name)
    candidate_payload = [candidate_payload_from_candidate(candidate) for candidate in candidates]
    try:
        open_selected_candidate(page, search_input, selected_candidate, search_config, entity_name)
    except CandidateOpenError as exc:
        raise CandidateOpenError(str(exc), candidate_payload) from exc
    page.wait_for_timeout(int(search_config.get("post_click_wait_seconds", 3)) * 1000)
    return str(selected_candidate["text"]), str(selected_candidate["href"]), candidate_payload


def submit_search_and_retry(
    page: Page,
    search_input: Any,
    result_selectors: list[str],
    search_config: dict[str, Any],
    timeout_ms: int,
) -> list[dict[str, Any]]:
    navigation_timeout_ms = int(search_config.get("navigation_timeout_seconds", 8)) * 1000
    try:
        with page.expect_navigation(wait_until="domcontentloaded", timeout=navigation_timeout_ms):
            search_input.press("Enter")
    except PlaywrightTimeoutError:
        try:
            search_input.press("Enter")
        except Exception:
            return []

    page.wait_for_timeout(int(search_config.get("post_click_wait_seconds", 3)) * 1000)
    return find_result_candidates(page, result_selectors, timeout_ms)


def candidate_payload_from_candidate(candidate: dict[str, Any]) -> dict[str, str]:
    return {
        "text": str(candidate.get("text", "")),
        "href": str(candidate.get("href", "")),
        "selector": str(candidate.get("selector", "")),
        "position": str(candidate.get("position", "")),
        "entity_tag": str(candidate.get("entity_tag", "")),
    }


def find_result_candidates(page: Page, selectors: list[str], timeout_ms: int) -> list[dict[str, Any]]:
    deadline = time.monotonic() + (timeout_ms / 1000)
    while time.monotonic() < deadline:
        candidates: list[dict[str, Any]] = []
        seen_hrefs: set[str] = set()
        for selector in selectors:
            locator = page.locator(selector)
            count = min(locator.count(), 10)
            for index in range(count):
                item = locator.nth(index)
                try:
                    if not item.is_visible(timeout=300):
                        continue
                except Exception:
                    continue
                if "page-result-card" in selector:
                    candidate = extract_page_result_card_candidate(item, selector, index)
                    if not candidate:
                        continue
                    normalized_href = str(candidate.get("href", "")).strip()
                    dedupe_key = normalized_href or f"{selector}:{index}:{candidate.get('text', '')}"
                    if dedupe_key in seen_hrefs:
                        continue
                    seen_hrefs.add(dedupe_key)
                    candidates.append(candidate)
                    continue
                try:
                    text = normalize_text(item.inner_text(timeout=500))
                except Exception:
                    text = ""
                try:
                    href = item.get_attribute("href", timeout=500) or ""
                except Exception:
                    href = ""
                if not href:
                    try:
                        href = item.locator("a[href*='/profile/']").first.get_attribute("href", timeout=500) or ""
                    except Exception:
                        href = ""
                if href and "/profile/" in href:
                    normalized_href = href.strip()
                    if normalized_href in seen_hrefs:
                        continue
                    seen_hrefs.add(normalized_href)
                    candidates.append(
                        {
                            "text": text,
                            "href": normalized_href,
                            "locator": item,
                            "selector": selector,
                            "position": index,
                        }
                    )
        if candidates:
            return candidates
        page.wait_for_timeout(400)
    return []


def extract_page_result_card_candidate(item: Any, selector: str, index: int) -> dict[str, Any] | None:
    try:
        title_node = item.locator("[data-testid='page-result-card-header-title']").first
        text = normalize_text(title_node.inner_text(timeout=500))
        if not text:
            text = normalize_text(title_node.get_attribute("title", timeout=500) or "")
    except Exception:
        text = ""

    if not text:
        return None

    href = ""
    try:
        href = item.locator("a[href*='/profile/']").first.get_attribute("href", timeout=500) or ""
    except Exception:
        href = ""

    entity_tag = ""
    try:
        entity_tag = normalize_text(
            item.locator("[data-testid='page-result-card-entity-tag']").first.inner_text(timeout=500)
        )
    except Exception:
        entity_tag = ""

    try:
        click_target = item.locator("[data-testid='page-result-card-header-title'] button").first
        click_target.wait_for(state="visible", timeout=500)
    except Exception:
        click_target = item

    return {
        "text": text,
        "href": href.strip(),
        "locator": click_target,
        "selector": selector,
        "position": index,
        "entity_tag": entity_tag,
    }


def choose_best_candidate(
    candidates: list[dict[str, Any]], entity_name: str
) -> dict[str, Any]:
    target_light = normalize_name_light(entity_name)
    target_aggressive = normalize_name_aggressive(entity_name)
    target_base = strip_parenthetical_suffix(entity_name)

    exact_light_matches = []
    exact_aggressive_matches = []
    near_matches = []
    for candidate in candidates:
        text = str(candidate["text"])
        candidate_light = normalize_name_light(text)
        candidate_aggressive = normalize_name_aggressive(text)
        candidate_base = strip_parenthetical_suffix(text)
        if target_light and candidate_light == target_light:
            exact_light_matches.append(candidate)
            continue
        if target_aggressive and candidate_aggressive == target_aggressive:
            exact_aggressive_matches.append(candidate)
            continue
        if is_clear_near_match(target_light, target_base, candidate_light, candidate_base):
            near_matches.append(candidate)

    if len(exact_light_matches) == 1:
        return exact_light_matches[0]
    if len(exact_light_matches) > 1:
        raise SearchAmbiguityError(
            f"Multiple exact PitchBook matches found for '{entity_name}'.",
            [candidate_payload_from_candidate(candidate) for candidate in candidates],
        )

    if len(exact_aggressive_matches) == 1:
        return exact_aggressive_matches[0]
    if len(exact_aggressive_matches) > 1:
        raise SearchAmbiguityError(
            f"Multiple aggressively normalized PitchBook matches found for '{entity_name}'.",
            [candidate_payload_from_candidate(candidate) for candidate in candidates],
        )

    if len(near_matches) == 1:
        return near_matches[0]
    if len(near_matches) > 1:
        raise SearchAmbiguityError(
            f"Multiple plausible PitchBook matches found for '{entity_name}'.",
            [candidate_payload_from_candidate(candidate) for candidate in candidates],
        )

    candidate_payload = [candidate_payload_from_candidate(candidate) for candidate in candidates]
    if not candidates:
        raise NoCandidatesFoundError(f"No usable PitchBook candidates were captured for '{entity_name}'.", candidate_payload)
    raise NoSafeMatchError(f"No safe PitchBook match found for '{entity_name}'.", candidate_payload)


def is_clear_near_match(
    target_light: str,
    target_base: str,
    candidate_light: str,
    candidate_base: str,
) -> bool:
    if not target_light or not candidate_light:
        return False
    if target_base and candidate_base and target_base == candidate_base:
        return True
    if candidate_light.startswith(target_light + " (") or target_light.startswith(candidate_light + " ("):
        return True
    if candidate_light.startswith(target_light + " -") or target_light.startswith(candidate_light + " -"):
        return True
    if candidate_light.startswith(target_light + " ") or target_light.startswith(candidate_light + " "):
        return True
    return False


def open_selected_candidate(
    page: Page,
    search_input: Any,
    candidate: dict[str, Any],
    search_config: dict[str, Any],
    entity_name: str,
) -> None:
    navigation_timeout_ms = int(search_config.get("navigation_timeout_seconds", 8)) * 1000
    locator = candidate.get("locator")
    if locator is None:
        raise CandidateOpenError(f"No locator available to open '{entity_name}'.")

    try:
        with page.expect_navigation(wait_until="domcontentloaded", timeout=navigation_timeout_ms):
            locator.click()
        return
    except Exception:
        pass

    try:
        link = locator.locator("a[href*='/profile/']").first
        with page.expect_navigation(wait_until="domcontentloaded", timeout=navigation_timeout_ms):
            link.click()
        return
    except Exception:
        pass

    try:
        reopen_search_for_keyboard(search_input, search_config, entity_name)
        arrow_count = int(candidate.get("position", 0)) + 1
        with page.expect_navigation(wait_until="domcontentloaded", timeout=navigation_timeout_ms):
            for _ in range(arrow_count):
                search_input.press("ArrowDown")
                page.wait_for_timeout(150)
            search_input.press("Enter")
        return
    except PlaywrightTimeoutError as exc:
        raise NavigationOpenTimeoutError(
            f"PitchBook result open timed out for '{entity_name}' after "
            f"{int(search_config.get('navigation_timeout_seconds', 8))} seconds."
        ) from exc
    except Exception as exc:
        raise CandidateOpenError(
            f"Failed to open selected PitchBook result for '{entity_name}' by click or keyboard fallback."
        ) from exc


def reopen_search_for_keyboard(search_input: Any, search_config: dict[str, Any], entity_name: str) -> None:
    search_input.click()
    try:
        search_input.fill("")
    except Exception:
        search_input.press("Control+A")
        search_input.press("Backspace")
    search_input.fill(entity_name)
    search_input.page.wait_for_timeout(int(search_config.get("post_fill_wait_milliseconds", 1200)))


def verify_opened_result(
    page: Page,
    config: dict[str, Any],
    requested_entity_name: str,
    extracted_fields: dict[str, str | None],
) -> None:
    auth_ok = is_authenticated(page, dict(config["auth"]))
    display_name = extracted_fields.get("display_name") or ""
    entity_type = extracted_fields.get("entity_type") or ""
    name_matches = names_reasonably_match(requested_entity_name, display_name)
    page_type_ok = "/profile/" in page.url.lower() and bool(entity_type)

    details = {
        "requested_entity_name": requested_entity_name,
        "display_name": display_name,
        "entity_type": entity_type,
        "final_url": page.url,
        "auth_ok": auth_ok,
        "name_matches": name_matches,
        "page_type_ok": page_type_ok,
    }
    if not auth_ok:
        raise VerificationError("Post-click verification failed: auth is no longer valid.", details)
    if not name_matches:
        raise VerificationError("Post-click verification failed: opened result does not match requested entity.", details)
    if not page_type_ok:
        raise VerificationError("Post-click verification failed: opened page type was not as expected.", details)


def save_success_artifacts(
    run_dir: Path,
    config: dict[str, Any],
    entity_name: str,
    selected_result_text: str,
    selected_result_href: str,
    candidate_results: list[dict[str, str]],
    page: Page,
    extracted_fields: dict[str, str | None],
    started_at: datetime,
    runtime_seconds: float,
    trace_path: str | None,
    trace_note: str,
) -> None:
    result = {
        "site_name": config["site_name"],
        "search_query": entity_name,
        "selected_result_text": selected_result_text,
        "selected_result_href": selected_result_href,
        "candidate_results": candidate_results,
        "final_url": page.url,
        "authenticated": True,
        "extracted_at": started_at.isoformat(),
        "runtime_seconds": round(runtime_seconds, 2),
        "fields": extracted_fields,
        "artifacts": {
            "screenshot_path": str((run_dir / "page.png").resolve()),
            "html_path": str((run_dir / "page.html").resolve()),
            "trace_path": trace_path,
            "auth_status_json": str((run_dir / "auth_status.json").resolve()),
            "auth_status_log": str((run_dir / "auth_status.log").resolve()),
        },
    }
    (run_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    write_status_log(
        run_dir,
        {
            "site_name": config["site_name"],
            "search_query": entity_name,
            "selected_result_text": selected_result_text,
            "selected_result_href": selected_result_href,
            "final_url": page.url,
            "authenticated": True,
            "trace_note": trace_note,
            "status": "ok",
        },
    )
    page.screenshot(path=str(run_dir / "page.png"), full_page=True)
    (run_dir / "page.html").write_text(page.content(), encoding="utf-8")


def save_failure_artifacts(
    run_dir: Path,
    config: dict[str, Any],
    entity_name: str,
    page: Page | None,
    error: Exception,
    trace_path: str | None,
    trace_note: str,
    candidate_results: list[dict[str, str]] | None = None,
    verification_details: dict[str, Any] | None = None,
) -> None:
    final_url = page.url if page is not None else ""
    authenticated = is_authenticated(page, dict(config["auth"])) if page is not None else False
    failure = {
        "site_name": config["site_name"],
        "search_query": entity_name,
        "final_url": final_url,
        "authenticated": authenticated,
        "error_type": type(error).__name__,
        "error_message": str(error),
        "trace_path": trace_path,
        "trace_note": trace_note,
        "candidate_results": candidate_results or [],
        "verification_details": verification_details or {},
    }
    (run_dir / "failure.json").write_text(json.dumps(failure, indent=2, ensure_ascii=False), encoding="utf-8")
    write_status_log(
        run_dir,
        {
            "site_name": config["site_name"],
            "search_query": entity_name,
            "final_url": final_url,
            "authenticated": authenticated,
            "trace_note": trace_note,
            "status": "error",
            "error_type": type(error).__name__,
            "error_message": str(error),
            "candidate_count": len(candidate_results or []),
        },
    )
    if page is None:
        return
    try:
        page.screenshot(path=str(run_dir / "page.png"), full_page=True)
        (run_dir / "page.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    args = parse_args()
    config_path = Path(args.config).resolve()
    config = load_config(config_path)
    output_dir = resolve_path(str(config["output_dir"]))
    output_dir.mkdir(parents=True, exist_ok=True)

    started_at = datetime.now(timezone.utc)
    run_dir = output_dir / started_at.strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True, exist_ok=True)

    cdp_url = str(config["cdp_url"])
    started_monotonic = time.monotonic()
    trace_started = False
    trace_note = "trace_not_attempted"
    page: Page | None = None
    context: BrowserContext | None = None
    candidate_results: list[dict[str, str]] | None = None

    with sync_playwright() as playwright:
        browser: Browser | None = None
        try:
            browser = playwright.chromium.connect_over_cdp(cdp_url)
            target_host = urlparse(str(config["target_url"])).netloc.lower()
            context = choose_context(browser)
            page = choose_page(context, target_host)
            trace_started, trace_note = start_trace_if_possible(context)

            open_pitchbook_home(page, config)
            authenticated = wait_for_authenticated(page, dict(config["auth"]), timeout_seconds=6)
            if not authenticated:
                raise RuntimeError(
                    "Auth check failed after attach. "
                    f"Final URL: {page.url}. "
                    "Log into PitchBook manually in the dedicated Chrome profile and rerun the search script."
                )

            selected_text, selected_href, candidate_results = search_entity(page, config, args.entity_name)
            extracted_fields = extract_fields(page, list(config.get("fields", [])))
            verify_opened_result(page, config, args.entity_name, extracted_fields)
            trace_path = stop_trace_if_started(context, run_dir, trace_started)
            runtime_seconds = time.monotonic() - started_monotonic
            save_success_artifacts(
                run_dir=run_dir,
                config=config,
                entity_name=args.entity_name,
                selected_result_text=selected_text,
                selected_result_href=selected_href,
                candidate_results=candidate_results,
                page=page,
                extracted_fields=extracted_fields,
                started_at=started_at,
                runtime_seconds=runtime_seconds,
                trace_path=trace_path,
                trace_note=trace_note,
            )
        except PlaywrightTimeoutError as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(
                run_dir,
                config,
                args.entity_name,
                page,
                exc,
                trace_path,
                trace_note,
                candidate_results=candidate_results,
            )
            raise SystemExit(f"Playwright timeout: {exc}") from exc
        except SearchAmbiguityError as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(
                run_dir,
                config,
                args.entity_name,
                page,
                exc,
                trace_path,
                trace_note,
                candidate_results=exc.candidates,
            )
            raise SystemExit(str(exc)) from exc
        except (NoCandidatesFoundError, NoSafeMatchError, CandidateOpenError) as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(
                run_dir,
                config,
                args.entity_name,
                page,
                exc,
                trace_path,
                trace_note,
                candidate_results=getattr(exc, "candidates", candidate_results),
            )
            raise SystemExit(str(exc)) from exc
        except VerificationError as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(
                run_dir,
                config,
                args.entity_name,
                page,
                exc,
                trace_path,
                trace_note,
                candidate_results=candidate_results,
                verification_details=exc.details,
            )
            raise SystemExit(str(exc)) from exc
        except Exception as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(
                run_dir,
                config,
                args.entity_name,
                page,
                exc,
                trace_path,
                trace_note,
                candidate_results=candidate_results,
            )
            raise SystemExit(str(exc)) from exc
        finally:
            if browser is not None:
                browser.close()

    print(f"PitchBook search extraction complete. Artifacts written under: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
