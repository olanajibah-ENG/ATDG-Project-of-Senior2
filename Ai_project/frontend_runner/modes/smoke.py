"""Standalone F6 smoke mode."""

import re
import time
from collections import deque
from urllib.parse import urljoin, urlparse

try:
    from ..guard import GuardError, validate_redirect_url
except ImportError:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from guard import GuardError, validate_redirect_url

CHECK_NAMES = (
    "page_loads",
    "not_blank",
    "title_present",
    "no_js_errors",
    "no_failed_requests",
    "no_broken_images",
    "no_horizontal_overflow",
    "broken_links",
)


def _safe_slug(url: str) -> str:
    parsed = urlparse(url)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", parsed.path.strip("/")).strip("-")
    return slug[:50] if slug else "home"


def _normalized(url: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(fragment="").geturl()


def _check(name: str, status: str, message=None) -> dict:
    return {"name": name, "status": status, "message": message}


def cap_crawl_urls(root: str, discovered: list, depth: int, max_pages: int) -> list:
    if depth == 0:
        return [_normalized(root)]
    origin = f"{urlparse(root).scheme}://{urlparse(root).netloc}".rstrip("/")
    urls = [_normalized(root)]
    seen = set(urls)
    for href in discovered:
        normalized = _normalized(href)
        if normalized.startswith(origin) and normalized not in seen:
            seen.add(normalized)
            urls.append(normalized)
            if len(urls) >= min(max_pages, 10):
                break
    return urls


def run_smoke(browser, spec: dict, out_dir) -> dict:
    """Run desktop/mobile smoke checks and return result payload fields."""
    root = spec["target_url"]
    depth = spec["crawl_depth"]
    max_pages = spec["max_pages"]
    navigation_ms = spec["timeouts"]["navigation_ms"]
    root_origin = f"{urlparse(root).scheme}://{urlparse(root).netloc}".rstrip("/")

    pages = []
    traces = {}
    visited_by_viewport = set()
    blocked = False
    root_error = None
    runner_started = time.monotonic()

    viewports = spec["viewports"]
    for viewport in viewports:
        name = viewport["name"]
        context = browser.new_context(
            viewport={"width": viewport["width"], "height": viewport["height"]},
            accept_downloads=False,
            user_agent=spec["user_agent"],
        )

        def abort_download(route, request):
            nonlocal blocked
            try:
                validate_redirect_url(request.url)
            except GuardError:
                # Only document navigations flag the run as blocked; a
                # subresource/beacon with an over-long or odd URL is aborted
                # silently so third-party analytics cannot sink the run.
                if request.resource_type == "document":
                    blocked = True
                route.abort("blockedbyclient")
                return
            if request.resource_type in ("media", "other"):
                route.abort()
            else:
                route.continue_()

        context.route("**/*", abort_download)
        context.on("close", lambda: None)

        trace_path = out_dir / f"trace-{name}.zip"
        context.tracing.start(screenshots=True, snapshots=True, sources=True)

        queue = deque([root])
        normalized_seen = set()

        while queue and len(normalized_seen) < max_pages:
            if time.monotonic() - runner_started >= spec["timeouts"]["total_ms"] / 1000:
                root_error = {"code": "runner_timeout", "message": f"The runner reached its {int(spec['timeouts']['total_ms'] / 1000)}-second total timeout."}
                break
            url = queue.popleft()
            url = _normalized(url)
            if url in normalized_seen:
                continue
            normalized_seen.add(url)

            if not url.startswith(root_origin):
                continue

            page = context.new_page()
            for opened in list(context.pages):
                if opened != page:
                    opened.close()
            page_errors = []
            console_errors = []
            request_failures = []
            bad_responses = []

            page.on("pageerror", lambda exc, arr=page_errors: arr.append(str(exc)))
            page.on("console", lambda msg, arr=console_errors: arr.append(msg.text) if msg.type == "error" else None)

            def on_requestfailed(request, arr=request_failures):
                if request.is_navigation_request() or urlparse(request.url).netloc == urlparse(url).netloc:
                    arr.append(request.url)

            def on_response(response, arr=bad_responses):
                if urlparse(response.url).netloc == urlparse(url).netloc and response.status >= 400:
                    arr.append((response.url, response.status))

            page.on("requestfailed", on_requestfailed)
            page.on("response", on_response)

            started = time.monotonic()
            http_status = None
            navigation_error = None
            try:
                validated = validate_redirect_url(url)
                response = page.goto(validated["url"], wait_until="load", timeout=navigation_ms)
                http_status = response.status if response is not None else None
                if url == root and response is not None:
                    content_type = (response.headers or {}).get("content-type", "")
                    if "text/html" not in content_type.lower() and "application/xhtml+xml" not in content_type.lower():
                        root_error = {"code": "non_html_root", "message": "The root URL did not return HTML.", "details": {"content_type": content_type or None}}
            except GuardError as exc:
                navigation_error = exc
                http_status = None
                blocked = True
                if url == root:
                    root_error = {"code": "blocked_by_guard", "message": str(exc), "details": exc.details}
            except Exception as exc:
                navigation_error = exc
                http_status = None
                if url == root:
                    root_error = {"code": "root_unreachable", "message": "The root URL could not be loaded.", "details": {"exception": exc.__class__.__name__}}
            load_ms = int((time.monotonic() - started) * 1000)

            if navigation_error is not None:
                checks = [_check("page_loads", "failed", str(navigation_error))]
                checks.extend(_check(n, "skipped", "root/navigation unavailable") for n in CHECK_NAMES[1:])
                screenshot = None
            else:
                try:
                    title = page.title().strip()
                    body_text = page.evaluate("() => (document.body?.innerText || '').replace(/\\s+/g,' ').trim()")
                    meaningful_element = page.evaluate("""() => Boolean(document.querySelector('h1,h2,h3,p,button,input,select,textarea,img,video,canvas,svg'))""")
                    horizontal = page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
                    images = page.eval_on_selector_all("img", "imgs => imgs.map(img => ({visible: !!(img.offsetWidth || img.offsetHeight || img.getClientRects().length), complete: img.complete, naturalWidth: img.naturalWidth}))")
                    hrefs = page.eval_on_selector_all("a[href]", "links => links.map(a => a.href)")
                except Exception:
                    title = ""
                    body_text = ""
                    meaningful_element = False
                    horizontal = False
                    images = []
                    hrefs = []

                screenshot_dir = out_dir / "screenshots"
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                screenshot = f"screenshots/{_safe_slug(url)}_{name}.png"
                page.screenshot(path=str(out_dir / screenshot), full_page=True)

                broken_images = [img for img in images if img.get("visible") and not (img.get("complete") and img.get("naturalWidth", 0) > 0)]

                failed_requests = bool(request_failures or bad_responses)
                broken_links = []
                for href in hrefs:
                    if urlparse(href).netloc != urlparse(url).netloc:
                        continue
                    try:
                        validate_redirect_url(href)
                        probe = context.request.get(href, timeout=5000)
                        if probe.status >= 400:
                            broken_links.append(href)
                    except Exception:
                        broken_links.append(href)

                checks = [
                    _check("page_loads", "passed" if http_status and 200 <= http_status < 400 else "failed", None if http_status and 200 <= http_status < 400 else f"HTTP {http_status}"),
                    _check("not_blank", "passed" if body_text or meaningful_element else "failed", None if body_text or meaningful_element else "Blank page"),
                    _check("title_present", "passed" if title else "failed", None if title else "Title is empty"),
                    _check("no_js_errors", "passed" if not page_errors and not console_errors else "failed", "; ".join(page_errors + console_errors)[:500] if page_errors or console_errors else None),
                    _check("no_failed_requests", "passed" if not failed_requests else "failed", "Failed request or 4xx/5xx response" if failed_requests else None),
                    _check("no_broken_images", "passed" if not broken_images else "failed", "Broken image detected" if broken_images else None),
                    _check("no_horizontal_overflow", "passed" if not horizontal else "failed", "Horizontal overflow detected" if horizontal else None),
                    _check("broken_links", "passed" if not broken_links else "failed", "Broken same-origin link detected" if broken_links else None),
                ]

                if depth == 1:
                    try:
                        discovered = page.eval_on_selector_all("a[href]", "links => links.map(a => a.href)")
                        for href in discovered:
                            normalized = _normalized(href)
                            if normalized.startswith(root_origin) and normalized not in normalized_seen:
                                queue.append(normalized)
                    except Exception:
                        pass

            pages.append({
                "url": url,
                "viewport": name,
                "http_status": http_status,
                "load_ms": load_ms,
                "screenshot": screenshot,
                "checks": checks,
            })
            visited_by_viewport.add((name, url))
            page.close()

        context.tracing.stop(path=str(trace_path))
        traces[name] = trace_path.name
        context.close()

    return {"pages": pages, "steps": [], "traces": traces, "blocked": blocked, "root_error": root_error}


def cap_crawl_urls(root_url: str, links: list[str], depth: int, max_pages: int = 10) -> list[str]:
    """Return deterministic normalized same-origin URLs with the depth/page cap."""
    root = _normalized(root_url)
    root_origin = f"{urlparse(root).scheme}://{urlparse(root).netloc}".rstrip("/")
    if depth == 0:
        return [root]
    queue = deque([root])
    seen = set()
    ordered = []
    while queue and len(seen) < max_pages:
        url = queue.popleft()
        url = _normalized(url)
        if url in seen:
            continue
        seen.add(url)
        ordered.append(url)
        if url == root:
            for href in links:
                normalized = _normalized(href)
                if normalized.startswith(root_origin) and normalized not in seen:
                    queue.append(normalized)
    return ordered
