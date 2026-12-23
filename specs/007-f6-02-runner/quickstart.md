# F6 Spec 02 — Runner CLI Quickstart

## Prerequisites

- Docker available.
- A public smoke fixture reachable from the runner container.
- A named Docker volume for `/out`, or an acceptance harness that reads a named volume without adding a host bind mount.
- No Mongo, Redis, Celery, UPM, Docker socket, or host bind mount is required for standalone runner verification.

## Build

```powershell
docker build -t atdg-f6-runner:1 frontend_runner
```

## Run a smoke spec

Generate a base64 JSON string using the accepted smoke contract, then run:

```powershell
docker volume create f6-runner-out

docker run --rm `
  --name f6_runner_smoke `
  --read-only `
  --tmpfs /tmp:rw,nosuid,nodev `
  --cap-drop ALL `
  --security-opt no-new-privileges `
  --pids-limit 256 `
  --memory 1g `
  --cpus 1 `
  --shm-size 512m `
  --mount type=volume,source=f6-runner-out,target=/out `
  -e F6_RUN_SPEC_B64="<base64-json>" `
  atdg-f6-runner:1
```

Read `/out/result.json` from a later read-only helper container or by copying the named-volume archive through an acceptance harness.

## Expected valid result

- Exit `0` for a completed smoke run, regardless of failed smoke checks.
- `result.json` schema `1`, mode `smoke`, `blocked=false`, `error=null` for normal page loading.
- Desktop/mobile screenshots and traces are present.
- Each visited page/viewport pair contains exactly the eight smoke checks.
- Crawl depth `1` with a 50-link fixture visits at most 10 normalized unique same-origin pages.

## Failure checks

- Malformed `F6_RUN_SPEC_B64`: exit `2`.
- Loopback/private/link-local/metadata target or blocked redirect: exit `3`; blocked result when output is writable.
- Root unreachable or non-HTML: exit `4`.
- Internal 150-second timeout: exit `124` where the process is not externally SIGKILLed.
- External OOM/SIGKILL: exit `137`.
- Unexpected/internal/output failure: exit `70`.

## Container policy checks

```powershell
docker run --rm atdg-f6-runner:1 sh -c 'id -u; id -un; test -w /out || true'
```

Acceptance should confirm:

- UID is nonzero and user is `pwuser`.
- `/out` is writable while root and runtime paths are read-only.
- Writing outside `/out` or `/tmp` fails.
- Chromium launches without a privileged sandbox and reports sandbox status through Playwright startup.

## Fixture acceptance

The fixture should expose real HTTP responses with measurable planted faults:

- One blank page.
- One untitled page.
- One page with a console error and no-JS-error failure.
- One page with a broken image.
- One page with horizontal overflow.
- One broken same-origin link.
- One 50-link page used to prove the 10-page crawl cap.
- One page that redirects to `169.254.169.254` or otherwise to a blocked address.

All planted results must come from real page content and network responses, not canned runner product code.

### Chromium-only local runner image

The regular runner image remains the default. If downloading its prebuilt Playwright base fails, the same runner sources can be built with the pinned Playwright 1.55.0 Chromium headless shell and its operating-system dependencies, without installing unused browsers:

```powershell
docker build -f Ai_project/frontend_runner/Dockerfile.chromium -t atdg-f6-runner:1 Ai_project/frontend_runner
```

This alternative retains the non-root runner user and the unchanged egress proxy / container security configuration. In the local manual acceptance, the alternative image launched Chromium as UID 1001. The F6 API uses `F6_WORKER_BROKER_URL` and `F6_WORKER_RESULT_BACKEND` on Redis DB 1; Compose forwards these into AI web. A real smoke run completed on both desktop and mobile with 16 passed checks and five artifacts; screenshot and trace downloads returned 200. A failed queue dispatch now closes a still-queued run atomically, releases the rate-limit slot, and keeps any already-claimed run intact if the broker acknowledgement was lost.
