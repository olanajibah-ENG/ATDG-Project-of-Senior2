# F6 Spec 02 — Standalone Runner Contract

## Invocation

```text
F6_RUN_SPEC_B64=<base64-of-utf8-json>
F6_EGRESS_PROXY=<optional, not used for Spec 02 standalone routing>
```

The runner writes:

```text
/out/result.json
/out/screenshots/*.png
/out/trace-desktop.zip
/out/trace-mobile.zip
```

The runner may use a Docker named volume or archive mechanism for `/out`. It must not require a host bind mount.

## Input JSON

```json
{
  "schema": 1,
  "run_id": "fr_3f9a1c2b7d4e",
  "mode": "smoke",
  "target_url": "https://example.com/",
  "crawl_depth": 1,
  "max_pages": 10,
  "viewports": [
    {"name": "desktop", "width": 1280, "height": 800, "mobile": false},
    {"name": "mobile", "width": 375, "height": 667, "mobile": true}
  ],
  "timeouts": {
    "navigation_ms": 30000,
    "total_ms": 150000
  },
  "user_agent": "ATDG-FrontendTester/1.0"
}
```

### Input rules

- Base64 must decode to strict UTF-8 JSON.
- Unknown fields are rejected.
- `mode` must be exactly `smoke`.
- `crawl_depth` must be `0` or `1`.
- `max_pages` must be `1` through `10`.
- Viewport names, dimensions, and `mobile` flags must match the two fixed contracts.
- Navigation timeout is clamped to `30000` ms; total timeout is clamped to `150000` ms.
- `target_url` is public HTTP/HTTPS on ports 80/443 and has no userinfo or blocked resolved address.
- No `start_cmd`, executable, scripts, shell, secrets, scenario steps, or observe fields are accepted.

## Output JSON

```json
{
  "schema": 1,
  "mode": "smoke",
  "blocked": false,
  "error": null,
  "started_at": "2026-12-02T12:00:00Z",
  "finished_at": "2026-12-02T12:00:41Z",
  "pages": [
    {
      "url": "https://example.com/",
      "viewport": "desktop",
      "http_status": 200,
      "load_ms": 700,
      "screenshot": "screenshots/home_desktop.png",
      "checks": [
        {"name": "page_loads", "status": "passed", "message": null},
        {"name": "not_blank", "status": "passed", "message": null},
        {"name": "title_present", "status": "passed", "message": null},
        {"name": "no_js_errors", "status": "passed", "message": null},
        {"name": "no_failed_requests", "status": "passed", "message": null},
        {"name": "no_broken_images", "status": "passed", "message": null},
        {"name": "no_horizontal_overflow", "status": "passed", "message": null},
        {"name": "broken_links", "status": "passed", "message": null}
      ]
    }
  ],
  "steps": [],
  "traces": {
    "desktop": "trace-desktop.zip",
    "mobile": "trace-mobile.zip"
  }
}
```

## Smoke Check Contract

Each visited page/viewport pair contains exactly these check names, in this order:

1. `page_loads`
2. `not_blank`
3. `title_present`
4. `no_js_errors`
5. `no_failed_requests`
6. `no_broken_images`
7. `no_horizontal_overflow`
8. `broken_links`

All statuses are `passed`, `failed`, or `skipped`. Messages are plain text and must never contain HTML or secrets.

## Browser Guard Contract

The runner must abort before body processing for:

- Non-HTTP(S) scheme.
- Username/password in URL.
- Ports not `80` or `443`.
- URL length above 2048.
- Localhost and loopback names/addresses.
- Private, link-local, metadata, CGNAT, multicast, reserved, or IPv4-mapped IPv6 ranges.
- Any redirect whose resolved target belongs to a blocked range.
- DNS answers containing a mix of public and blocked addresses.

Downloads are rejected, popup pages are closed, and WebRTC is restricted/disabled.

## Exit Code Contract

| Exit | Meaning | Result behavior |
|---:|---|---|
| `0` | Valid run completed normally | Write result JSON regardless of smoke check pass/fail. |
| `2` | Invalid input/schema/base64 | No browser launch required; no result required. |
| `3` | Browser guard blocked navigation | Write blocked result when `/out` is writable. |
| `4` | Root unreachable or non-HTML | Write dedicated `root_unreachable` or `non_html_root` result. |
| `124` | Internal navigation or total timeout | Write `runner_timeout` result when output is writable. |
| `137` | External OOM/SIGKILL | No guaranteed valid result. |
| `70` | Unexpected/internal or output failure | Write `runner_internal_error` when possible. |

## Trace and Screenshot Contract

- Trace names are exactly `trace-desktop.zip` and `trace-mobile.zip`.
- Screenshot names are relative under `screenshots/` and end in `_desktop.png` or `_mobile.png`.
- A screenshot is produced per visited page/viewport pair.
- Trace files are written under `/out` and returned as relative paths in `result.json`.
