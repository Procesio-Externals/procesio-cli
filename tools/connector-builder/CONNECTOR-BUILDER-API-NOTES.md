# Connector Builder — API notes (durable)

Hard-won facts about the AI Connector Builder backend so future sessions don't re-derive them. Source repo (the app itself): the AI Connector Builder checkout — see its `documentation/03-API-REFERENCE.md`, `04-PIPELINE-ENGINE.md`, and `deploy/Caddyfile.example`.

## What the platform is

A FastAPI + Postgres app that generates **.NET/C# PROCESIO Custom Action connectors** from API docs via an 8-stage LLM pipeline (LiteLLM, vendor-agnostic). A standalone compiler service runs `dotnet restore/build/pack` and returns a `.nupkg`. Frontend is Next.js. Admin-configurable: prompts, spec modules, examples, validation rules all editable through the API (the "knowledge" endpoints).

## Base URL & routing (verified live 2026-06-30)

- Production host: `https://connector-builder.procesio.app`. Caddy reverse-proxies **`/api/*` → backend** (the `/api` prefix is stripped before reaching FastAPI). So the REST surface documented without a prefix in `03-API-REFERENCE.md` lives under **`/api`** in production.
  - `GET https://connector-builder.procesio.app/api/auth/me` → works.
  - The bare host root serves the Next.js frontend (so `GET /health` at the root returns the SPA 404, not the backend health — health is a backend route under `/api` semantics in prod).
- Dev: backend at `:8000`, frontend at `:3001`. Swagger at `/docs`, OpenAPI at `/openapi.json`.
- Tool default base = `https://connector-builder.procesio.app/api`; override with env `CONNECTOR_BUILDER_BASE_URL`.

## Auth — BOTH modes are just a bearer token

`backend/app/core/permissions.py::get_current_user` requires `Authorization: Bearer <token>`. If the token **starts with `acb_`** it's looked up as an API key (sha256 hash match in the `api_keys` table); otherwise it's verified as a JWT access token.

So:
1. **API key**: `Authorization: Bearer acb_...` — verbatim, no login call. Simplest. The key belongs to a specific user (and inherits that user's role).
2. **Username/password**: `POST /api/auth/login {"email","password"}` → `{"access_token","refresh_token","token_type":"bearer"}`; use the `access_token` as the bearer. (The login field is **`email`**, not `username`.)

The provided account (a platform login email) and the provided API key `acb_...091` both resolve to the **same admin user** (`role: admin`), so the tool can reach every `/admin/*` endpoint. There is no functional difference between the two modes for this account beyond JWT expiry vs. a long-lived key.

Roles: `viewer` / `builder` / `admin`. Most build endpoints need `builder` or `admin`; knowledge/config/users/issues need `admin`.

## Pipeline state machine (drives the agent's `next-step`)

`status` (overall) × `step_status` decide what to call next:

- `pending` → `start-build` (full auto) OR `gather` (manual, synchronous GATHER+CLARIFY).
- `clarifying` (after gather) → `answer --answers '{...}'` (keys are the question ids) → moves to `planning`.
- `planning` (plan present) → `approve-plan` (→ generate) or `revise-plan --feedback`.
- `generating` + `step_status=waiting_user` → review files, then `approve-generate` (→ validate/compile/fix/deliver) or `regenerate` / `regenerate-file`.
- `validating` + `waiting_user` → `validate-autofix` | `validate-continue` | `validate-return-to-generate`.
- `failed` → `retry [--from-step N]` (1-3 single stage; 4-5 generate→deliver; ≥6 compile→deliver) or `reset` (only from failed/clarifying/planning).
- `completed` → `download-artifact`.
- Jump anywhere with `override-stage --target-step N --target-status running|waiting_user`. **Semantics matter**: `running` clears the target step's own data and re-runs it; `waiting_user` PRESERVES the target step's data and just re-opens its review screen (use this to revisit a plan without wiping it — otherwise `revise-plan` returns "no plan to revise").

## Endpoints worth knowing

- `GET /builds` paginates (`per_page` max 500) with `status` / `archive_status` / `created_by` filters. Each build carries `version_prefix`/`version_build`/`package_version`.
- `PATCH /builds/{id}/version` only works at **step 3 (Plan) + waiting_user**, and only allows non-decreasing semver.
- Binary endpoints (stream, not JSON): `GET /builds/{id}/artifact` (the `.nupkg`), `…/files/{file}/download`, `…/files/download-all` (zip). The tool's `download` helper streams these to `--out` and reads the real filename from `Content-Disposition`.
- `POST /admin/build-selftest` compiles a trivial 2-file C# project end-to-end — a fast health check of the compiler service without burning LLM tokens.
- **Knowledge** = how the builder itself is tuned. `GET/POST/PUT/DELETE /admin/knowledge/{module_type}/{name}` where `module_type ∈ {prompt, spec_module, example, validation_rule, clarification}`. After editing, `POST /admin/config/reload` to refresh the in-memory cache. Editing `spec_module`/`example`/`prompt` changes generation quality for **all future builds** — this is the deepest improvement loop.

## Errors

Backend returns `{"detail": "..."}` on error (FastAPI default). The compiler internal API returns `{"detail","error_code"}`. The tool maps non-2xx → `ApiError` (`auth_failed` for 401/403, else `api_error`) and surfaces the server `detail` in the message.

## PROCESIO interop (the whole point)

The connector this platform builds is a PROCESIO Custom Action package. The `procesio` tool already installs one:

```
procesio customaction-upload --file <connector.nupkg>   # POST /api/actions multipart field "package" → {id}
procesio customaction-list                              # confirm it installed
procesio customaction-delete --id <actionId>           # uninstall before re-upload
```

End-to-end loop: `connector-builder download-artifact` → `procesio customaction-upload` → exercise it in a PROCESIO process (run-process / forms / webhooks) → capture failures → feed them back via `connector-builder revise-plan` / `regenerate-file` / (for systemic issues) `knowledge-update` → recompile → re-upload. The **connector-builder agent** encodes this loop; the procesio agent's build-and-test playbook governs the PROCESIO-side testing.

## Tool internals

- Dir name is hyphenated → modules imported by BARE name (`import client`, `from handlers import builds`) with the tool root on sys.path (see `main.py`); tests use an importlib-alias conftest (`cb_*`), NO `tests/__init__.py`, unique `test_cb_*` basenames.
- `tool.yaml` is GENERATED by `gen_manifest.py` from the live `ACTIONS` dict; never hand-edit actions/args.

## Live-run learnings (first real E2E build, 2026-06-30)

Built a "Send Slack Message" custom action (Slack `chat.postMessage`) end-to-end to exercise the tool+agent. The pipeline ran correctly through create → gather → clarify (10 PROCESIO-aware questions) → plan → generate (6 files, idiomatic SDK code) → compile. Operational facts learned:

- **Synchronous LLM endpoints return 504 at the proxy but COMPLETE server-side.** `gather`, `answers` (PLAN), and `revise-plan` each took longer than Caddy's upstream timeout → without `--wait` the tool got a clean `api_error` 504. The backend kept working. **Handled since v0.2:** pass `--wait` to `gather` / `answer` / `revise-plan` and the tool swallows a 502/503/504 (or client-side timeout) and polls `get-build` to the settled state (`--wait-timeout` default 600s, `--poll-interval` 8s), returning the full build detail with `waited`/`settled` markers. A standalone `wait-build --build-id [--until settled|terminal]` blocks after the fast background stages (`approve-generate`/`retry`/`start-build`) until compile finishes. Robustness detail: the wait guards on `updated_at` advancing past a pre-trigger baseline so a fast poll can't return the stale pre-stage `waiting_user` state. `approve-plan` / `approve-generate` / `retry` return fast (background tasks), so no 504 there.
- **clarification_questions shape:** `{"questions": [ {id, question, default, options, context, category, required}, ... ]}` — a dict with a `questions` list, NOT a bare list. Each question carries a sensible `default`; answering `{id: default}` for all is a good baseline. The CLARIFY stage is PROCESIO-aware (asks about Credentials_Rest vs secret text, tab structure, FeComponentType, HTTP-200-but-ok=false handling, namespace/class naming).
- **Generated code quality is high:** correct `Ringhel.Procesio.Action.Core` decorators (`ClassDecorator`, `FETabDecorator`, `FEDecorator` Type=`Credentials_Rest`, `BEDecorator`, `Validator`), `IAction`, `APICredentialsManager`. Matches the procesio-custom-actions skill conventions.
- **COMPILE blocker — NU1301 restoring the PROCESIO SDK from GitHub Packages.** `compile attempt_1` fails: "Failed to retrieve information about 'Ringhel.Procesio.Action.Core' from remote source 'https://nuget.pkg.github.com/PROCESIO/download/ringhel.procesio.action.core/index.json'." This is **NU1301 (source/package-index access)**, not NU1102 (missing version) — so the pinned version (`1.41.0`) is NOT the cause. `GET /admin/platform-settings` shows `github_packages_pat_set: true` and `POST /admin/platform-settings/test-nuget` returns "PAT is valid" — but test-nuget only checks the ORG index (`/PROCESIO/index.json`), not the package-level download index, so it passing does not prove the SDK package is restorable. `POST /admin/build-selftest` returns "pass" because its trivial 2-file project does NOT reference the SDK, so it never exercises the GitHub Packages restore. **Net: the connector-builder compiler cannot download the PROCESIO SDK package** — a server-side PAT package-scope / egress issue. Fix is platform-side (grant the GitHub Packages PAT read access to the `Ringhel.Procesio.Action.Core` package, or mirror the SDK to a reachable feed), then `retry --from-step 6`. The generated code is already correct and waiting; once restore works, compile→deliver→`download-artifact`→`procesio customaction-upload` completes unchanged.
- **MSYS path-conversion gotcha (Git Bash on Windows):** the `api --path /admin/...` escape hatch gets its leading-slash path rewritten to `C:/Program Files/Git/admin/...` by MSYS, causing a 404. Run those calls with `MSYS_NO_PATHCONV=1` (or from PowerShell). First-class actions are unaffected (they build the path internally).

## .NET 10 runtime and the knowledge overrides (2026-10-21)

PROCESIO prod runs custom actions on Action-Execution v3 (`net10.0`, `Ringhel.Procesio.Action.Core` 2.1.0) since 2026-10-21, and the builder now generates for it: plan `target_framework: net10.0`, Action-Core 2.1.0 with Newtonsoft.Json 13.0.4 (2.1.0 depends on it, so 13.0.3 is a NU1605 downgrade), compiler image on the .NET 10 SDK. A finished package carries only `lib/net10.0/` and declares one `net10.0` dependency group. Verified end to end on prod: build, compile, upload to PROCESIO, run inside a process, exact outputs. A net8.0 package built earlier still loads on the v3 runtime.

- **Only three libraries are host copies on the v3 runtime:** Action-Core 2.1.0, Newtonsoft.Json 13.0.4 and DocumentFormat.OpenXml 3.5.1. CsvHelper, HtmlAgilityPack, MsgReader, PdfPig and SimMetrics are no longer on the host, so the copy bundled in the package is the one that loads. A host copy still wins over a bundled one of the same name, so code compiled against a different version of those three can throw `MissingMethodException` at run time.
- **The host caps the Action-Core pin (measured locally, 2026-11).** A package compiled against a newer Action-Core than the host doesn't load, even if it uses nothing new: `Could not load file or assembly 'Ringhel.Procesio.Action.Core, Version=...'`. Upload probably won't catch it (read in the source, not measured). Move the pin only after a stable release of the host does. Inside the framework, the internal `procesio-release core-pins` checks this: the `verdict` has to be `can_move`, and `highest_safe_pin` is the ceiling. Probe results are in `tools/procesio/PROCESIO-CUSTOM-ACTION-NOTES.md`. The internal spec `todo/procesio-action-core-2-2-adoption.md` lists what the move involves.
- **The builder's pin is a ceiling plus a floor (since Action-Core 2.2.0).** The knowledge names 2.2.0, the prod host's version, as the ceiling, and the plan picks it only when the connector declares `CredentialDefaults` or calls `SetBaseUrl` (the plan fields `credential_defaults` and `host_constants`); any other connector compiles against 2.1.0, which loads on a 2.2.0 host and on hosts that have not moved. A validation rule refuses any other version, and a deterministic compile fix raises a too-low pin when the code uses a 2.2.0 member. `core-pins` reads only the FIRST `x.y.z` on each line that names `Ringhel.Procesio.Action.Core` in `nuget-packages.md` and `plan.md`, so keep the ceiling first on those lines and write the floor where the package name is not repeated; the verdict is then `aligned`.
- **Generated code reads JSON with date parsing off (knowledge since 2026-11-30).** Newtonsoft's `JObject.Parse` / `JArray.Parse` / `JToken.Parse` turn every ISO date-time string into a date token; measured with Newtonsoft.Json 13.0.4 on a UTC host, `"2026-11-30T10:00:00+02:00"` reads back as `11/30/2026 08:00:00` and re-serializes as `2026-11-30T08:00:00+00:00` (a date-only string survives; a typed model's `string` property keeps the text). A generated pass-through helper did exactly that in an end-to-end build. The builder's `generate-file.md` rule 34 and `patterns.md` now prescribe `JsonConvert.DeserializeObject<JArray|JObject>(text, new JsonSerializerSettings { DateParseHandling = DateParseHandling.None })`, every knowledge snippet follows it, and a knowledge test guards the snippets. When reviewing a generated connector, a remaining `JObject.Parse` on a response or a JSON input is a bug.
- **Knowledge additions eat the plan/clarify spec budget.** Prod counts spec tokens with tiktoken `cl100k_base`, which comes to about 0.92 of `chars / 4` for these files. The Action-Core 2.2.0 additions took the total to 33,924 against a 34,000 plan/clarify `max_spec_tokens`, so a later addition silently drops modules unless the budget rises with it (`update-config --which pipeline`, and the repo's `config/pipeline.yaml` seed). Count before shipping a knowledge change, not after.
- **Running the builder's backend tests on a Windows box with Application Control:** a freshly created venv can't load compiled wheels (`ImportError: DLL load failed while importing _pydantic_core: An Application Control policy has blocked this file.`). Run the suite in a `python:3.12-slim` container with the checkout mounted (`pip install -r backend/requirements.txt`, then `pytest` in `backend/`). The suite rewrites line endings in `config/*.yaml` of the mounted checkout; restore those before committing. A deep venv path can also break `litellm`'s install on the 260-character path limit.
- **SDK restore from GitHub Packages works** (Action-Core 2.1.0 restores fine); the NU1301 blocker recorded in June is resolved.
- **Knowledge overrides beat the baked files.** Each knowledge module resolves as: tombstone, else an admin DB override, else the base file baked into the image. An override does not follow later edits of the base, so after changing a base file always check `knowledge-list --module-type <type>` for `"source": "database"` rows of the same name and rewrite them with `knowledge-update --content-file <the committed file>`. Never `knowledge-delete` an override to "fall back" to the base: delete writes a tombstone that hides the base file as well. Read the result back with `knowledge-get` and compare it byte for byte; an earlier override had been stored with every em-dash as mojibake (`â€”`).
- **Pipeline config also lives in the DB** (seeded once from `config/pipeline.yaml`). A YAML change only affects a fresh seed; change prod with `update-config --which pipeline --data '{"stages": {...}}'` (merged per stage and validated before saving) and check `get-config --which pipeline` → `budget_warnings`. clarify/plan `max_spec_tokens` below `spec_tokens_total` means those stages silently drop spec modules.
- **Upload error 261 on a nullable output:** `int?` with `Expects = ExpectedType.Number` compiles but PROCESIO rejects the upload ("ValidatorAttribute.Expects value type does not match the property type"). Use a non-nullable `int` (document what 0 means) or a string. Encoded in the builder's `decorators.md`.
- **Some API hosts are unreachable from PROCESIO.** A connector can run fine and still time out on its HTTP call because PROCESIO's egress cannot reach that host (seen with `api.agify.io` and the other APIs on its server). Probe a host first from PROCESIO itself: `procesio credential-create --dry-run` with a no-auth `REST API` credential runs a live connection test from PROCESIO's servers.
- **A credential-free connector pauses at validate** on the warning "No new HttpClient" (the rule expects `Credentials.Client`). It is non-blocking: `validate-continue` proceeds, and a raw `HttpClient` call works on the PROCESIO runtime.

## A list output with no `Expects` cannot be bound in PROCESIO (2026-10-29)

- **Symptom:** the package compiles, uploads and runs, but the designer flags the output field "Error: data type mismatch." for ANY variable bound to it (JSON, text, list), and the process stays invalid (the CLI's create gate reports BE 100 "An unexpected error occurred."). `customaction-test` fails the same way with a 400 `variables[0].DataType ... {null} to type 'System.Guid'`.
- **Cause:** a `JArray` (or `JObject`) output declared `FeComponentType.DataType` with `[Validator(IsRequired = false)]` and no `Expects`. PROCESIO stores such a property with `dataTypeId: null` (read it back from `GET /api/Actions/node?getFullAction=true&isCustom=true`), so no variable type matches it. The builder's own `decorators.md` spec allows this ("object outputs set no `Expects`") while another paragraph of it says a JSON result is a STRING output; the generator followed the first.
- **Workaround that works today:** ask for the JSON as text in the requirements ("returns the holidays as JSON text"). The plan then declares a `string` output with `Expects = ExpectedType.String`, it binds to a text variable, and the run returns the JSON. Verified end to end (build, upload, run in a process).
- **Lasting fix (not done):** make `decorators.md` say one thing (a list or object result is a `string` output with `ExpectedType.String`, or find the `Expects` value PROCESIO maps to a JSON data type) and update any DB override of it (see the knowledge-override rules above).

## The web UI flow (2026-10-29)

- `/builds/new` takes the docs URLs (one per line) and free-text "Additional Requirements"; **Create Build** opens the build page in state `pending`. **Start Build** there runs Gather and Clarify and STOPS at the questions (the manual flow), unlike the API's `start-build`, which runs everything without pausing.
- Pauses for the user: Clarify (question cards with the default pre-selected, plus a chat box; "Submit Answers & Continue to Planning"), Plan ("Approve & Generate Code"; the chat revises the plan), Generate ("View" opens a file with "Instructions for this file" and "Regenerate This File"; "Accept & Continue"), Validate when it has findings ("Continue" / "Return to Generate"). Deliver shows "Download Artifact" (the `.nupkg`).
- Typical stage times for a one-endpoint connector: Gather 60 to 75 s, Plan about 50 s, Generate 20 to 30 s, Compile + Deliver about 20 s. The page updates by itself while a stage runs.
- The build page shows the build's cost, duration and token count, and the build logs name the LLM models used. The dashboard (`/`) lists every user's builds.

## Package version: unique per upload, every part at most 65535 (2026-10-30)

- Every build starts at `1.0.0.<build>` (`1.0.0.1`), and the model picks the package id (seen for one API: `NagerDate`, `Nager.Date`, `NagerHolidays`, `NagerDateHolidayApi`). PROCESIO refuses a package whose id and version it already holds with different content (207, see the procesio notes), so before uploading a rebuild, raise the version at the Plan stage: `set-version --major/--minor/--patch` (or the version boxes on the Plan screen).
- **Each part must stay at or below 65535** (the .NET assembly version limit). `PATCH /builds/{id}/version` accepts a bigger number, and then Compile fails all eight attempts with "The specified version string '1.0.88711.1' does not conform to the required format" while the Fix stage burns LLM calls on it. A builder-side check on set-version would catch it.
- Validation has three outcomes: no findings (the build goes straight on to Compile, no pause), warnings ("Continue" / "Return to Generate"), or errors ("Auto-Fix & Continue" / "Continue Anyway" / "Return to Generate"). For the same requirements the model's code lands in any of the three from one build to the next (a plain `HttpClient` gives the warning; one passed as a parameter gives the error "No HttpClient constructor parameter").

## Generated actions must not declare an Azure Storage credential (2026-11)

On PROCESIO v3.1.0 a custom action that declares an `AZURE_STORAGE` credential receives null at
run time, with no error (Action-Execution has no builder for that type). When a connector targets
Azure Storage, generate it with a custom or REST credential carrying the account name and key.
Detail: tools/procesio/PROCESIO-CUSTOM-ACTION-NOTES.md.

## 503 on every endpoint: find the pod, not the code (2026-12)

`503 ... failure to get a peer from the ring-balancer` on every path, `/auth/me` included, means the
gateway in front of the builder has no ready backend pod. The app code is not the first suspect.

- **Where it runs.** Not on any workstation: a Kubernetes cluster managed through Bunnyshell
  (environment `j1D583nxkp`, component `connector-builder-app`, namespace `env-ozmaxm`). Local
  Docker being up or down has no effect on it.
- **How to look.** `bunnyshell get-environment-kube-config --id j1D583nxkp` gives a namespace-scoped
  kube-config (it holds a token: keep it in a scratch folder and delete it after). Then
  `kubectl get pods -n env-ozmaxm` and `kubectl get events -n env-ozmaxm --sort-by=.lastTimestamp`.
  Events older than about an hour are dropped, except a repeating warning, whose `count` and
  `firstTimestamp` keep the whole story. Node listing is forbidden to this account.
- **Failure seen.** A new backend pod scheduled on a node without an NFS client could not mount the
  `ReadWriteMany` Longhorn volume `connector-builder-compiler-artifacts` (Longhorn serves RWX over
  NFS): `FailedMount ... mount -t nfs ... bad option; ... you might need a /sbin/mount.<type> helper
  program`, retried every two minutes for as long as the pod lived. The fix belongs to the cluster
  (an NFS client on every node); a redeploy only helps when the scheduler picks another node.
- **Why that is a full outage.** The backend Deployment rolls with `maxSurge: 0`,
  `maxUnavailable: 1` (k8s/app/base/backend/deployment.yaml), so the old pod is removed before the
  new one starts. A new pod that never starts leaves no backend at all.
- **Why nobody noticed.** Deploy Latest and the Bunnyshell workflow both report success without
  waiting for the pod to become ready. After any push, run `connector-builder check` before calling
  the deploy done.
