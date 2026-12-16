# PROCESIO AI (dashboard assistant, internal code AAT): how to drive and test it

Recorded 2026-11 from the Web-Api, AAT-Orchestration and AAT-Worker sources and from live calls on
the DEV environment. No secrets here.

## What it is

The dashboard panel "PROCESIO AI" (Chat and Autonomous modes) builds and runs PROCESIO resources
from natural language. The request path:

1. Dashboard -> Web-Api `/api/aat/*` (tenant = the authenticated profile + `workspaceid` header).
2. Web-Api -> AAT-Orchestration (repo `PROCESIO/Agents-and-Tools-Orchestrator`): stores the turn,
   one turn at a time per conversation, builds history, mints a turn token, queues on RabbitMQ.
3. AAT-Worker (repo `PROCESIO/Agents-and-Tools-Worker`) runs **opencode** with the workspace's
   AI key; opencode calls the **aat-runtime MCP server**, which lives in THIS repo
   (`webplatform/aat_mcp`) and runs the procesio CLI with the user's "AI assistant" API key.
4. Autonomous mode: the Orchestrator's planner is plain code; each step is one worker turn that ends
   with an `<<<AAT-CONTROL>>>` line (continue / done / blocked).

The feature flag is `WEBAPI_FeatureFlags__Aat`; where it is off, `/api/aat/*` answers
FEATURE_DISABLED.

## Driving it from the CLI

The `procesio` tool wraps the endpoints: `aat-ask` (chat turn, waits, returns answer + timing),
`aat-goal` (autonomous run), `aat-status`, `aat-cancel`, `aat-sessions`, `aat-settings`.
An **API-key profile works** on `/api/aat/*` (needs the AAT permissions); a cookie session is not
required. Ids (`messageId`, `sessionId`, `runId`) are minted by the caller, so a turn can be polled
or cancelled before the POST answers.

| Endpoint | Shape |
|---|---|
| `POST /api/aat/messages` | `{messageId, sessionId, message}` -> `{sessionId, messageId, status}` |
| `GET /api/aat/messages/{id}` | `status` queued / processing / done / error / cancelled; `resultSummary` = the answer; `artifacts` is a JSON **string**; `answeredBy` set when merged into a newer turn |
| `POST /api/aat/runs` | `{runId, sessionId, goal, maxSteps?}` |
| `GET /api/aat/runs/{id}` | `status` running / done / blocked / failed / cancelled; `currentStep`, `maxSteps`, `stateSoFar` (JSON string) |
| `GET /api/aat/sessions` | `{items, nextCursor}`; `/{id}/messages` = chat lines |
| `GET /api/aat/settings/ai-credential`, `/api-key` | which credential / key, never the secret |

**Status codes are rewritten by Web-Api:** an upstream POST answer with a body comes back 200
(including 202 and 429), an empty body comes back 404 (including Orchestrator 500s), and any failing
GET comes back 404. Do not test for 429/500 at the Web-Api edge; read the body.

## Limits worth knowing before testing

- Per turn: 60 model iterations, 1800 s; each tool call 180 s server / 200 s client.
- Per autonomous run: 25 steps by default (`maxSteps` overrides).
- History: 15 lines / 14,000 characters, user and assistant lines only, so **tool outputs of
  earlier turns are not remembered**. A follow-up that relies on an id only a tool returned loses it.
- Concurrency: 5 turns per worker pod, one per conversation (up to 100 queued, then 429 in the body).
  **A handful of concurrent build turns has stalled the shared worker for the whole instance**: when
  testing a shared environment keep one or two turns in flight, not a fan-out.

## The AI credential

PROCESIO AI uses only the **key** (`Password` field) of the workspace's "AI OpenAI Compatible"
credential; it becomes `OPENAI_API_KEY` for opencode. The model comes from the worker's config, not
the credential, and URL / OutputMode / ToolChoice / StrictSchema / MaxTokens are not used by AAT
(they are used by Web-Api's own AI-credential code and its Test connection).

**Decided 2026-11 (PRC-6128): other providers are to be supported.** The direction is that PROCESIO AI
honours the credential's URL and model, so any OpenAI-compatible provider works, rather than only
labelling the fields it ignores. Until that ships, only an OpenAI key on OpenAI's endpoint works.

**Test connection with a relative Test endpoint calls the wrong URL.** `TryBuildTestUri` (Web-Api,
`CredentialsAIOpenAICompatible.cs`) REPLACES the base URL's path with a relative endpoint instead of
appending it: `https://api.openai.com/v1` + `/models` -> `https://api.openai.com/models` -> 404 with
an empty body, shown as the generic "AI provider error" (CONNECT_TO_API_ERROR). The template's default
Method is also wrong for OpenAI: POST, while `/v1/models` answers only to GET. Measured on QA
2026-12-16 (the join rule itself read in Web-Api v3.6.0-rc.1), base URL `https://api.openai.com/v1/`, one working key:

| Method | Test endpoint | Result |
|---|---|---|
| POST (default) | `/models` (default) | 400 |
| GET | `/models` | 400 |
| POST | `/v1/models` | 400 |
| GET | `/v1/models` | 200 |
| GET | empty (falls back to `/v1/models`) | 200 |

So set **GET** and `/v1/models`. Once the platform appends the endpoint to the base path (the run time
already does), `/v1/models` stops being right for a base URL that ends in `/v1`; an **absolute** Test
endpoint, `https://api.openai.com/v1/models`, is right under both rules
(read in the source, not measured). A failed test leaves the credential `status:false`
but does not stop PROCESIO AI from answering (it uses the key only).

To change one field of the credential without exposing the key: GET it, change the field, PUT the
same DTO with `put-credentials` (see "Editing a credential without destroying its secret" in
PROCESIO-API-NOTES.md); compare a hash of the key before and after, never print it.

## What functional testing showed (2026-11, DEV)

Measured by sending the same prompts to PROCESIO AI and to an agent using the procesio CLI, and
verifying every result independently. Rules that came out of it:

- **Verify, never trust the answer.** The assistant reported links as "checked" that it never
  opened, gave URLs on another environment's host (production forms host, an old SaaS API host) and
  miscounted its own actions. Open every link, read every row back, run every process yourself.
- **Form links** have the shape `<forms host>/forms/<formId>#<workspaceId>` (or the custom URL's
  tiny URL). The forms host answers HTTP 200 for ANY path and sends unknown routes to
  `/forms/demo`, which shows "Form not found", so a status code proves nothing about a form link;
  open it and look for the form.
- **Runs drop out of the run list after a few minutes.** `GET /api/Projects/{id}/instances` lists
  only live instances; finished runs are under `/history`. The assistant's `list_instances` tool
  reads the live list, so "look at the last run" works only for a run made minutes ago.
- **A turn that hits the 1800 s limit can keep the worker busy**, and new turns may then stay
  `queued` indefinitely even with one or two turns in flight. If a trivial probe turn stays queued
  for more than a few minutes, stop testing that environment: more turns will not drain, the worker
  needs a restart.
- **The approval gate refuses POST endpoint calls.** The aat-runtime gate uses
  `agents/_lib/reversibility.py`, whose irreversible verbs include `post` (meant for posting a message).
  It matches the HTTP-method prefix of the CLI's raw endpoint actions (`post-documenttemplate`,
  `post-datatypes`, `post-customurl-formtemplate`) and `request --method POST`, so the assistant cannot
  create a document template, a data model or a form's public link (PRC-6161). Check with
  `reversibility.match(<tool>, [<action>, ...])` before blaming the model.
- **No named tools for schedules, webhooks or documents**: the assistant reaches them through the
  generic tool and has to guess request bodies; expect step-cap exhaustion on those.
- **Simple builds are fast** (a typed Data Store with rows in ~25 s, a Decisional process in
  ~2 min); medium builds involving loops, error handling or scripts can exhaust the per-turn tool
  step budget and leave half-built resources behind.
