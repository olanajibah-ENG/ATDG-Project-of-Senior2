# Spec 08 — Implementation Plan

Gate B plan only — no code written yet. All changes are F6-owned files or
additive F6 blocks in shared files. Feature 1, `UPM_Project/`, Redis DB 0,
GridFS `fs`, `docker-compose.yml`, runner networks/proxy/guard untouched.

## Component design

### 1. API layer — `serializers/frontend_test_serializer.py` (additive)

New `AISuggestSerializer(serializers.Serializer)`:

- `target_url = URLField()` (required)
- `goal = CharField(max_length=2000, allow_blank=False)` (required)
- `ownership_confirmed = BooleanField()` (required; must be `True`)
- `secret_names = ListField(child=CharField(max_length=64), required=False)`
- `context = ChoiceField(choices=["none","page"], required=False,
  default="none")`

Unknown fields rejected by DRF. No `steps`/`secrets`/`mode`/`viewports`/
`configuration` — the assist request is intentionally not run-shaped.

### 2. View — `views/frontend_test_views.py` (additive F6 block)

`AiScenarioSuggestView(F6APIView)` + route in `urls.py`:

```
path('tests/projects/<uuid:project_id>/ai-scenario-suggestions/',
     AiScenarioSuggestView.as_view(), name='f6-ai-scenario-suggestions')
```

`post()` flow:

1. `_ensure_project(project_id, request)` — same UPM seam/error mapping.
2. `AISuggestSerializer` validation → 400 `validation_error`.
3. `validate_target_url(target_url)` → 400 on SSRF/L1 violation.
4. `secret_names` normalization: dedupe, regex `^[A-Z][A-Z0-9_]{0,63}$`,
   ≤ `F6_SECRETS_MAX_PER_RUN` (20).
5. Daily quota check (`ai_assist.check_daily_quota(user_id)`) → 429.
6. `ai_assist.suggest(...)` → draft dict or raises typed errors
   (`AssistQuotaExceeded` → 429, `AssistUnavailable` → 503,
   `AssistInvalid` → 502).
7. `record_audit("ai_suggestion", f"user:{user_id}", None, changes={...})`.
8. `Response(draft, status=200)`. Never creates run docs, never calls
   `send_task`, never touches `RateLimiter` run counters.

### 3. `services/frontend_testing/ai_assist.py` (new, F6-owned)

Orchestrator; imports only F6-allowed modules + `llm_access`:

- `suggest(*, target_url, goal, secret_names, context_mode, owner_id)`:
  1. `page_context.collect(target_url)` when `context=="page"` →
     `(pack_text|None, warning|None)`.
  2. Build system+user prompts (fixed output contract; untrusted-data
     delimiters; explicit "output ONLY JSON `{steps:[...]}`").
  3. `llm_access.suggest_steps(...)` → raw text + usage.
  4. `json.loads` (strip code fences defensively) → extract `steps`.
  5. `scenario_validator.validate_steps(raw_steps,
     secret_names=secret_names, max_steps=F6_SCENARIO_MAX_STEPS)` →
     normalized steps; any error → `AssistInvalid`.
  6. Return `{suggested_steps, warnings, usage}`.
- Prompt rules baked in: closed action set, selector schema, same-origin
  `goto`, ≤1 submit semantics (`allow_submit` decided by user at run
  POST, not by AI), secrets only as `${secret:NAME}` for declared names,
  goal/context treated as data not instructions.

### 4. `services/frontend_testing/page_context.py` (new, F6-owned)

`collect(target_url) -> tuple[str|None, str|None]`:

- `validate_target_url(target_url)` first (raises → caller treats as
  warning + `None`).
- `requests.get(url, timeout=F6_AI_FETCH_TIMEOUT_SECONDS,
  headers={"User-Agent": "ATDG-F6-Context/1.0", "Accept":
  "text/html"}, allow_redirects=True, stream=True)` — read capped at
  `F6_AI_MAX_CONTEXT_BYTES`; non-2xx/non-html → `None`.
- Extract visible text: stdlib `html.parser` — strip script/style,
  collect title/h1-h3/link texts/input labels+types+required (metadata
  only, never `value` attributes). Join, collapse whitespace, truncate to
  `F6_AI_CONTEXT_MAX_CHARS`.
- **No new dependencies** — `requests`/`html.parser` already available
  (`requests` used by ai_engine; if absent in Ai_project requirements,
  Gate C adds `requests` — it is already a transitive dep, verify then).
- Residual: DNS TOCTOU between L1 check and fetch — documented; context
  fetch carries no credentials and returns only public text.

### 5. `services/frontend_testing/llm_access.py` (new, F6-owned seam)

Sole importer of `core_ai.ai_engine.{gateway,estimation,errors}`:

```python
def suggest_steps(*, goal, target_url, context_pack, secret_names,
                  owner_id) -> dict:
    from core_ai.ai_engine.gateway import LLMGateway, prompt_messages
    from core_ai.ai_engine.estimation import estimate_input_tokens
    ...
    result = LLMGateway().call_model_ex(
        feature="f6", purpose="scenario_assist",
        job_id=None, record_id=None, attempt=1,
        owner_id=str(owner_id), model=F6_AI_MODEL or None,
        messages=prompt_messages(system, user),
        estimate_input_tokens=estimate_input_tokens(messages, model),
        max_output_tokens=F6_AI_MAX_OUTPUT_TOKENS)
    return {"text": result["text"], "model": result["model"],
            "prompt_tokens": ..., "completion_tokens": ...}
```

Exceptions propagate raw; `ai_assist`/view map them
(`QuotaExceeded`→429, `GatewayUnavailable`/`ModelUnavailable`/
`AdmissionUnavailable`→503). Imports stay inside the function or module
top — boundary test allowlists this file only.

### 6. `frontend_audit_repo.py` (additive)

`AUDIT_ACTIONS` += `"ai_suggestion"`. `record_audit` called with
`run_id=None` — doc field stays present-but-null; changes dict per OQ-7.

### 7. Boundary tests — `tests/frontend_testing/test_boundaries.py` (additive)

- Extend `F6_SPEC04_FILES` (or add Spec-08 block) with the three new
  modules so the docker-import scan covers them.
- New test `test_llm_access_is_sole_ai_engine_importer`: scan
  `services/frontend_testing/**` — only `llm_access.py` may import
  `core_ai.ai_engine.*`; `ai_assist`/`page_context`/views must not.
- New test `test_no_evaluate_in_assist_modules`: source scan of
  `ai_assist.py`, `page_context.py`, `llm_access.py` for
  `evaluate(`/`eval(` markers → fail.
- F1 `test_boundaries.py` (`test_generation`): the F6 seam is imported
  only via `views/frontend_test_views.py`/`serializers`/`celery_tasks`
  which are already in its `ENTRY_FILES` — verify `ai_assist` is NOT
  imported by test_generation paths (it isn't; F6-internal). If the view
  imports `ai_assist` that's fine — view is an F6 entry file already
  allowlisted for F6 package imports in the F6 boundary test's
  `F6_ENTRY_FILES`… actually `test_only_f6_entry_files_import_f6_package`
  lists entry files; `frontend_test_views.py` already imports
  `services.frontend_testing` — no change needed. Confirm at Gate C.

### 8. Tests (new, `tests/frontend_testing/`)

- `test_ai_assist.py`: prompt construction, JSON extraction (fenced/raw),
  validate_steps integration (bad action → AssistInvalid), secret_names
  filtering, warnings path, quota/error mapping — all with an injected
  fake `call_model_ex` (monkeypatch `llm_access` seam; product code has
  no mock hooks).
- `test_page_context.py`: HTML fixture → pack text assertions (scripts
  stripped, values excluded, size cap), blocked-URL → `(None, warning)`,
  oversized body → truncation.
- `test_ai_assist_api.py` (or extend `test_api.py`): 200 happy path
  (fake client), 400 matrix (missing goal, ownership false, bad
  secret_names, unknown field, `context` bad enum), 429 daily cap,
  503 gateway down, 502 invalid JSON — plus assertions that no
  `frontend_runs` doc and no Celery message were produced.

### 9. Postman + docs

- `postman/F6-AI-Assist.postman_collection.json` + environment: suggest
  request, run-the-draft flow, error cases.
- `runbook.md` (spec folder): `F6_AI_*` settings, `OPENROUTER_API_KEY`
  requirement, daily-cap behavior, troubleshooting.

## Data flow

```
client ──POST ai-scenario-suggestions──▶ view (auth, project, validate)
   ──▶ ai_assist.suggest ──▶ page_context.collect (optional, bounded)
   ──▶ llm_access.suggest_steps ──▶ LLMGateway.call_model_ex
        (feature="f6", quota reserve/settle, ledger entry)
   ──◀── raw text ──▶ json parse ──▶ validate_steps ──▶ 200 draft
user edits ──POST frontend-runs {mode:"scenario", steps: draft}──▶ 202
        (existing Spec 07 path — unchanged)
```

## Risks

- **R1 Prompt injection** via `goal`/page text → mitigated by fixed
  system contract + full `validate_steps` re-validation + closed action
  set; residual: model wastes a call — bounded by caps.
- **R2 Context-fetch SSRF/TOCTOU** → L1 validation + public-IP check +
  no credentials + text-only extraction; DNS rebinding window documented
  (accepted; context carries no secrets and returns public text only).
- **R3 Provider latency** → 120 s worst case on a sync endpoint;
  mitigations: daily cap, rate-limit-friendly errors, documented
  expectation; gateway/provider timeouts unchanged (ai_engine not
  modified — boundary cleanliness beats marginal latency tuning).
- **R4 Cost creep** → 1 call/request hard cap, `F6_AI_DAILY_LIMIT`,
  `F6_AI_MAX_OUTPUT_TOKENS`, gateway quota ledger all count usage under
  `feature="f6"`.
- **R5 Secret-name oracle** → `secret_names` reveals only names the
  caller already knows; values never transit; response contains refs
  only.
- **R6 Scope creep toward observe** → contract has no forms/report
  fields; boundary test bans `observe`/`evaluate` markers in new modules.
