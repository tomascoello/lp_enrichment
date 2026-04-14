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

from selectors import extract_field  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Attached-browser authenticated extraction trial.")
    parser.add_argument(
        "--config",
        default=str(SCRIPT_DIR / "config.json"),
        help="Path to the trial config JSON. Default: trials/authenticated_browser/config.json",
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


def extract_fields(page: Page, fields: list[dict[str, Any]]) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for field in fields:
        values[str(field["name"])] = extract_field(page, field)
    return values


def choose_context(browser: Browser) -> BrowserContext:
    if browser.contexts:
        return browser.contexts[0]
    return browser.new_context()


def choose_page(context: BrowserContext, target_url: str) -> Page:
    target = urlparse(target_url)
    target_host = target.netloc.lower()
    target_path = target.path.lower()

    scored_pages: list[tuple[int, Page]] = []
    for page in context.pages:
        current = urlparse(page.url or "")
        current_host = current.netloc.lower()
        current_path = current.path.lower()
        score = 0
        if page.url == target_url:
            score += 100
        if current_host == target_host:
            score += 20
        if target_path and target_path in current_path:
            score += 10
        if "/profile/" in current_path:
            score += 5
        if "/login" in current_path or "/signin" in current_path or "/sign-in" in current_path:
            score -= 50
        scored_pages.append((score, page))

    if scored_pages:
        scored_pages.sort(key=lambda item: item[0], reverse=True)
        best_score, best_page = scored_pages[0]
        if best_score > 0:
            return best_page
        return best_page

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


def save_success_artifacts(
    run_dir: Path,
    config: dict[str, Any],
    page: Page,
    authenticated: bool,
    extracted_fields: dict[str, str | None],
    started_at: datetime,
    runtime_seconds: float,
    trace_path: str | None,
    trace_note: str,
) -> None:
    result = {
        "site_name": config["site_name"],
        "target_url": config["target_url"],
        "final_url": page.url,
        "authenticated": authenticated,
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
            "target_url": config["target_url"],
            "final_url": page.url,
            "authenticated": authenticated,
            "trace_note": trace_note,
            "status": "ok",
        },
    )
    page.screenshot(path=str(run_dir / "page.png"), full_page=True)
    (run_dir / "page.html").write_text(page.content(), encoding="utf-8")


def save_failure_artifacts(
    run_dir: Path,
    config: dict[str, Any],
    page: Page | None,
    error: Exception,
    trace_path: str | None,
    trace_note: str,
) -> None:
    final_url = page.url if page is not None else ""
    authenticated = is_authenticated(page, dict(config["auth"])) if page is not None else False
    failure = {
        "site_name": config["site_name"],
        "target_url": config["target_url"],
        "final_url": final_url,
        "authenticated": authenticated,
        "error_type": type(error).__name__,
        "error_message": str(error),
        "trace_path": trace_path,
        "trace_note": trace_note,
    }
    (run_dir / "failure.json").write_text(json.dumps(failure, indent=2, ensure_ascii=False), encoding="utf-8")
    write_status_log(
        run_dir,
        {
            "site_name": config["site_name"],
            "target_url": config["target_url"],
            "final_url": final_url,
            "authenticated": authenticated,
            "trace_note": trace_note,
            "status": "error",
            "error_type": type(error).__name__,
            "error_message": str(error),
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

    with sync_playwright() as playwright:
        browser: Browser | None = None
        try:
            browser = playwright.chromium.connect_over_cdp(cdp_url)
            context = choose_context(browser)
            page = choose_page(context, str(config["target_url"]))
            trace_started, trace_note = start_trace_if_possible(context)

            timeout_ms = int(config.get("page_load_timeout_seconds", 30)) * 1000
            target_url = str(config["target_url"])
            if page.url != target_url:
                page.goto(target_url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(int(config.get("post_attach_wait_seconds", 2)) * 1000)

            authenticated = wait_for_authenticated(page, dict(config["auth"]), timeout_seconds=6)
            if not authenticated:
                raise RuntimeError(
                    "Auth check failed after attach. "
                    f"Final URL: {page.url}. "
                    "Log into PitchBook manually in the dedicated Chrome profile, open the target page there, "
                    "and rerun the script."
                )

            extracted_fields = extract_fields(page, list(config.get("fields", [])))
            trace_path = stop_trace_if_started(context, run_dir, trace_started)
            runtime_seconds = time.monotonic() - started_monotonic
            save_success_artifacts(
                run_dir=run_dir,
                config=config,
                page=page,
                authenticated=authenticated,
                extracted_fields=extracted_fields,
                started_at=started_at,
                runtime_seconds=runtime_seconds,
                trace_path=trace_path,
                trace_note=trace_note,
            )
        except PlaywrightTimeoutError as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(run_dir, config, page, exc, trace_path, trace_note)
            raise SystemExit(f"Playwright timeout: {exc}") from exc
        except Exception as exc:
            trace_path = stop_trace_if_started(context, run_dir, trace_started) if context is not None else None
            save_failure_artifacts(run_dir, config, page, exc, trace_path, trace_note)
            raise SystemExit(str(exc)) from exc
        finally:
            if browser is not None:
                browser.close()

    print(f"Attached-browser extraction complete. Artifacts written under: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
