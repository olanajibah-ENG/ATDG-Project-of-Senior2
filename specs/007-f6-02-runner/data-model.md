# F6 Spec 02 — Runner Data Model

## RunSpec

`F6_RUN_SPEC_B64` is the only external runner input in Spec 02.

| Field | Type | Required | Validation |
|---|---|---:|---|
| `schema` | integer | yes | Exactly `1`. |
| `run_id` | string | yes | Opaque; expected `fr_` plus 12 lowercase hex characters. |
| `mode` | string | yes | Exactly `smoke`. |
| `target_url` | string | yes | ≤2048 characters; HTTP/HTTPS; port 80/443; no userinfo; public resolved addresses only. |
| `crawl_depth` | integer | yes | Exactly `0` or `1`. |
| `max_pages` | integer | yes | Exactly `1` through `10`; values above `10` are rejected with invalid run spec. |
| `viewports` | array | no | If absent, defaults to desktop and mobile. If present, exact two entries required. |
| `timeouts.navigation_ms` | integer | no | Default `30000`; clamp to `30000` maximum. |
| `timeouts.total_ms` | integer | no | Default `150000`; clamp to `150000` maximum. |
| `user_agent` | string | no | Defaults to `ATDG-FrontendTester/1.0`; implementation MAY reject control/newline characters. |

Unknown fields are rejected. No `start_cmd`, secrets, scenario steps, observe fields, or arbitrary executable values are accepted.

## Viewport

| Field | Type | Rule |
|---|---|---|
| `name` | string | One of `desktop`, `mobile`. |
| `width` | integer | Desktop `1280`; mobile `375`. |
| `height` | integer | Desktop `800`; mobile `667`. |
| `mobile` | boolean | Desktop `false`; mobile `true`. |

## RunnerResult

| Field | Type | Required | Rule |
|---|---|---:|---|
| `schema` | integer | yes | Exactly `1`. |
| `mode` | string | yes | `smoke`. |
| `blocked` | boolean | yes | `true` when browser guard prevents usable navigation. |
| `error` | object/null | yes | Structured error for dedicated runner failure. |
| `started_at` | string | yes | ISO-8601 UTC timestamp. |
| `finished_at` | string | yes | ISO-8601 UTC timestamp. |
| `pages` | array | yes | Zero or more smoke page results. |
| `steps` | array | yes | Always `[]` in Spec 02 smoke. |
| `traces` | object | yes | Keys `desktop` and `mobile` when traces exist; relative paths under `/out`. |

## SmokePageResult

| Field | Type | Rule |
|---|---|---|
| `url` | string | Normalized visited public URL. |
| `viewport` | string | `desktop` or `mobile`. |
| `http_status` | integer/null | Final response status or null if no usable HTTP response. |
| `load_ms` | integer/null | DOM load duration or null on navigation failure. |
| `screenshot` | string | Relative path like `screenshots/home_desktop.png`. |
| `checks` | array | Exactly one entry per the eight named checks. |

## SmokeCheckResult

| Field | Type | Rule |
|---|---|---|
| `name` | string | Exactly one of the eight approved smoke check names. |
| `status` | string | Exactly `passed`, `failed`, or `skipped`. |
| `message` | string/null | Short plain text; never HTML. |

## RunnerError

| Field | Type | Rule |
|---|---|---|
| `code` | string | One of `invalid_run_spec`, `blocked_by_guard`, `root_unreachable`, `non_html_root`, `runner_timeout`, `runner_internal_error`. |
| `message` | string | Short human-readable plain text. |
| `details` | object | Optional structured details such as blocked URL/hostname/resolved address, navigation stage, or timeout. |

## Output Artifacts

| Artifact | Name | Rule |
|---|---|---|
| Result | `result.json` | Required for completed/blocked/root-failure/timeout cases when `/out` is writable. |
| Screenshot | `screenshots/<page_slug>_<viewport>.png` | PNG, relative to `/out`; visited page/viewport pair. |
| Desktop trace | `trace-desktop.zip` | Exactly one when desktop context completes or reaches trace-save-capable shutdown. |
| Mobile trace | `trace-mobile.zip` | Exactly one when mobile context completes or reaches trace-save-capable shutdown. |

## State Classification

Spec 02 is standalone and does not update backend run status. The result contract classifies browser outcomes as:

- Normal completed smoke run: `blocked=false`, `error=null`; check failures remain page/check data.
- Guard block: `blocked=true`, `error.code=blocked_by_guard`.
- Root unavailable: `blocked=false`, `error.code=root_unreachable`.
- Non-HTML root: `blocked=false`, `error.code=non_html_root`.
- Internal timeout: `blocked=false`, `error.code=runner_timeout`.
- Unexpected/internal or output failure: `blocked=false`, `error.code=runner_internal_error`.
