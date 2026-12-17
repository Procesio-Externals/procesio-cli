---
name: procesio
description: 'PROCESIO low-code automation platform (procesio.app/.com). Full 1:1 coverage of the Web API: every endpoint is an action (<method>-<path> names) plus ergonomic shortcuts, a generic `request`, and an `export` (.procesio Transport). Auth by API key (per-workspace), username/password (cookie session), or a bearer access token a host supplies through the environment credential backend, with a…'
---

# procesio

PROCESIO low-code automation platform (procesio.app/.com). Full 1:1 coverage of the Web API: every endpoint is an action (<method>-<path> names) plus ergonomic shortcuts, a generic `request`, and an `export` (.procesio Transport). Auth by API key (per-workspace), username/password (cookie session), or a bearer access token a host supplies through the environment credential backend, with a multi-credential profile store; --profile picks the account/key, --workspace-id sets the active workspace. Multi-environment: named <Client>-<ENV> environments (Main-PROD/QA/DEV built in, client envs added at runtime) each carry their own host URLs and bound credentials; switch the default with set-environment or per-call with --environment (unbound credentials stay on Main-PROD).

## How to call it

```bash
python scripts/run-tool.py procesio <action> [--args]
# e.g. procesio list-processes   (run and get the outputs: procesio run-process --id <id> --payload '{...}' --synchronous --timeout 120; without --synchronous it only starts the run and returns an instanceId)
```

One JSON object on stdout for success; `{"error": {"code", "message", "details"}}` and a non-zero exit on failure. Progress and logs go to stderr only.

**Start with `run-process`.**

## Credentials

Stored in the OS credential store, never in files. Missing ones are reported by `python scripts/list-tools.py`.

- `agents-and-tools:procesio:credentials` — JSON index of stored credential profiles. Profiles live under agents-and-tools:procesio:cred-<name> (API keys and username/password accounts). Manage with…
- `agents-and-tools:procesio:form-code-key` — OPTIONAL OVERRIDE of the passphrase a form's Data.code blob (the designer's 'Switch to code' CSS + JavaScript) is AES-encrypted with. The passphrase is PUBLIC,…

## Actions

### aat

| action | required args | what it does |
|---|---|---|
| `aat-ask` | — | Send one chat turn to PROCESIO AI (the dashboard assistant, AAT) and wait for it: POST /api/aat/messages then poll. Returns status, the answer, artifacts,… |
| `aat-cancel` | — | Stop a running PROCESIO AI chat turn (--message-id) or autonomous run (--run-id). |
| `aat-goal` | — | Start a PROCESIO AI autonomous run (POST /api/aat/runs) with a goal and wait for it; returns status, steps/notes, transitions and timing. --max-steps caps the… |
| `aat-sessions` | — | List PROCESIO AI conversations, or one conversation's chat lines with --session-id. |
| `aat-settings` | — | Which AI credential and AI-assistant API key PROCESIO AI uses in this workspace (names and ids only, never a secret). |
| `aat-status` | — | Status and result of one PROCESIO AI chat turn (--message-id) or autonomous run (--run-id). |

### add

| action | required args | what it does |
|---|---|---|
| `add-credential` | `--name`, `--type` | Store a new credential profile (apikey or userpass) in Credential Manager. |
| `add-environment` | `--name`, `--web-base`, `--app-base`, `--forms-base` | Add a client environment (<Client>-<ENV> + its host URLs) to the registry. |

### audit

| action | required args | what it does |
|---|---|---|
| `audit-export` | `--out`, `--date-from`, `--date-to` | Team workspaces only (the personal workspace writes no events and answers 400 1014). Export the audit log as a CSV file (GET /api/AuditLog/export) for a… |
| `audit-history` | `--kind` | Team workspaces only (the personal workspace writes no events and answers 400 1014). The audit history of one resource (--kind, --id), or of every custom… |
| `audit-log` | — | Team workspaces only (the personal workspace writes no events and answers 400 1014). The workspace audit log, newest first (GET /api/AuditLog), paged, filtered… |
| `audit-settings` | — | Team workspaces only (the personal workspace writes no events and answers 400 1014). Audit retention and export limits of this installation: retentionDays,… |
| `audit-users` | — | Team workspaces only (the personal workspace writes no events and answers 400 1014). The users that have events in this workspace's log (former members… |

### check

| action | required args | what it does |
|---|---|---|
| `check-auth` | — | Hit a live read endpoint to verify the profile authenticates. |

### create

| action | required args | what it does |
|---|---|---|
| `create-schedule` | `--payload` | Create a schedule (POST /api/Schedules) from a JSON --payload; --cron/--timezone sets a crontab recurrence. |

### credential

| action | required args | what it does |
|---|---|---|
| `credential-copy` | `--id`, `--from-workspace-id` | Copy a credential from another workspace into --workspace-id. The copy must pass its connection test before it is saved, and a name already taken in the target… |
| `credential-create` | — | Create a PROCESIO credential from --config (format: tools/procesio/dto/credential/description.md; schema: config.schema.json beside it).… |
| `credential-delete` | `--id` | Delete a resource by id (DELETE /api/Credentials/{id}). |
| `credential-edit` | `--id` | Edit a PROCESIO credential (--id; format: tools/procesio/dto/credential/description.md). DESIRED STATE: the --config you send REPLACES the whole definition -… |
| `credential-get` | `--id` | Get one resource by id (GET /api/Credentials/{id}). |
| `credential-test` | — | Live-test a credential config without saving it (POST /api/Credentials/test). |

### customaction

| action | required args | what it does |
|---|---|---|
| `customaction-delete` | `--id` | Uninstall a custom action (DELETE /api/actions/{id}). |
| `customaction-list` | — | List the workspace's custom actions (--all for the full catalog). |
| `customaction-test` | — | Run a single action in TEST mode and return its resolved result (--action + --values builds the request from the catalog, incl. a workspace custom action; or… |
| `customaction-upload` | `--file` | Install a custom action from a .nupkg package (POST /api/actions multipart). |

### datastore

| action | required args | what it does |
|---|---|---|
| `datastore-add-rows` | `--id`, `--rows` | Insert rows (POST /api/DataStore/{id}/rows) from a JSON --rows array. |
| `datastore-create` | `--payload` | Create a data store (POST /api/DataStore) from a JSON --payload. Column types take a GUID or a name (string, integer, double, float, boolean, datetime, guid,… |
| `datastore-delete` | `--id` | Delete a data store (DELETE /api/DataStore/{id}). |
| `datastore-delete-rows` | `--id` | Delete rows (DELETE /api/DataStore/{id}/rows) a --filter/--filters selects (filter mandatory). |
| `datastore-export-download` | `--id`, `--job-id`, `--out` | Download a finished CSV export (GET /api/DataStore/{id}/export-download/{jobId}) to --out. |
| `datastore-export-start` | `--id` | Start a CSV export job (POST /api/DataStore/{id}/export-start). |
| `datastore-from-data-model` | `--payload` | Create a data store from an existing data model (POST /api/DataStore/from-data-model). |
| `datastore-from-json` | `--payload` | Create a data store from raw JSON / a JSON URL (POST /api/DataStore/from-json). |
| `datastore-get` | `--id` | Get a data store's metadata (GET /api/DataStore/{id}). |
| `datastore-get-data-model` | `--id` | Get the data model backing a data store (GET /api/DataStore/{id}/data-model). |
| `datastore-get-rows` | `--id` | Read rows (POST /api/DataStore/{id}/rows/filter): paging on the query string, filter tree + sort in the body (--filters/--filter/--sort). |
| `datastore-import-failures` | `--id`, `--job-id` | Get a CSV import job's failures (GET /api/DataStore/{id}/import-failures/{jobId}). |
| `datastore-import-start` | `--id`, `--file` | Start a CSV import job (POST /api/DataStore/{id}/import-start) from a --file. |
| `datastore-list` | — | List data stores (GET /api/DataStore). --brief for id, name and column names only. |
| `datastore-list-restricted` | — | List data stores the caller is restricted to (GET /api/DataStore/restricted). |
| `datastore-modify-column` | `--id`, `--payload` | Modify one column (PATCH /api/DataStore/{id}/column) from --payload. |
| `datastore-update` | `--payload` | Update a data store's metadata (PUT /api/DataStore) from --payload (include id). Same column rules as datastore-create (type names, primary key). |
| `datastore-update-row` | `--id` | Update rows (PUT /api/DataStore/{id}/rows) — set --values on rows a --filter/--filters selects (filter mandatory). |

### datatype

| action | required args | what it does |
|---|---|---|
| `datatype-add-attribute` | `--id`, `--name`, `--data-type` | Add one attribute to a model — compiles it; a model-typed attr inlines the child + keeps it reusable. |
| `datatype-change-to-public` | `--root-id`, `--id` | Promote a private inner model (from fromJson) to public so it's reusable (POST /api/DataTypes/changeToPublic). |
| `datatype-clone` | `--root-id`, `--id` | Clone an inner data model (POST /api/DataTypes/clone). |
| `datatype-create` | — | Create a PROCESIO datatype from --config (format: tools/procesio/dto/datatype/description.md; schema: config.schema.json beside it).… |
| `datatype-delete` | `--id` | Delete a data model (DELETE /api/DataTypes/{id}). |
| `datatype-delete-attribute` | `--id`, `--attribute` | Delete one attribute (DELETE /api/dataTypes/attribute/{id}/{attrId}). |
| `datatype-edit` | `--id` | Edit a PROCESIO datatype (--id; format: tools/procesio/dto/datatype/description.md). DESIRED STATE: the --config you send REPLACES the whole definition. There… |
| `datatype-edit-attribute` | `--id`, `--attribute` | Edit one attribute (PUT /api/dataTypes/attribute/{id}). |
| `datatype-get` | `--id` | Get a data model with its attributes (GET /api/DataTypes/{id}). |

### delete

| action | required args | what it does |
|---|---|---|
| `delete-aat-settings-ai-credential` | — | DELETE /api/aat/settings/ai-credential [AatSettings] - Remove the workspace's AI credential: the assistant stops working until another is chosen. |
| `delete-aat-settings-api-key` | — | DELETE /api/aat/settings/api-key [AatSettings] - Revoke the calling user's AI assistant API key; it is deleted from the API keys list too. |
| `delete-actions-by-id` | `--id` | DELETE /api/Actions/{id} [Actions] - Permission required: CustomActions.Delete |
| `delete-actions-folders-by-id` | `--id` | DELETE /api/Actions/folders/{id} [Actions] - Permission required: ProcessDesigner.Delete |
| `delete-actions-templates-by-id` | `--id` | DELETE /api/Actions/templates/{id} [Actions] - Permission required: ProcessDesigner.Delete |
| `delete-apikey` | — | DELETE /api/ApiKey [ApiKey] - Permission required: ApiKey.Delete |
| `delete-apikey-by-id` | `--id` | DELETE /api/ApiKey/{id} [ApiKey] - Permission required: ApiKey.Delete |
| `delete-authentication-logout` | — | DELETE /api/Authentication/logOut [Authentication] - Permission required: None |
| `delete-by-masterworkspaceurl-by-workspaceurl-by-entityurl` | `--masterWorkspaceUrl`, `--workspaceUrl`, `--entityUrl` | DELETE /{masterWorkspaceUrl}/{workspaceUrl}/{entityUrl} [CustomUrl] - Permission required: None |
| `delete-by-tinyurl` | `--tinyUrl` | DELETE /{tinyUrl} [TinyUrlLaunch] |
| `delete-credentials-by-id` | `--id` | DELETE /api/Credentials/{id} [Credentials] - Permission required: Credentials.Delete |
| `delete-customurl-formtemplate-by-id` | `--id` | DELETE /api/CustomUrl/FormTemplate/{id} [CustomUrl] - Permission required: FormTemplate.Delete |
| `delete-customurl-masterworkspace-by-id` | `--id` | DELETE /api/CustomUrl/MasterWorkspace/{id} [CustomUrl] - Permission required: MasterWorkspace.Update |
| `delete-customurl-webhook-by-id` | `--id` | DELETE /api/CustomUrl/Webhook/{id} [CustomUrl] - Permission required: Webhook.Delete |
| `delete-customurl-workspace-by-id` | `--id` | DELETE /api/CustomUrl/Workspace/{id} [CustomUrl] - Permission required: Workspace.Delete |
| `delete-datastore-by-datastoreid-rows` | `--dataStoreId` | DELETE /api/DataStore/{dataStoreId}/rows [DataStore] - Delete rows from a data store from the viewer |
| `delete-datastore-by-id` | `--id` | DELETE /api/DataStore/{id} [DataStore] - Delete a data store by id |
| `delete-datatypes-attribute-by-rootdatatypeid-by-attributeid` | `--rootDataTypeId`, `--attributeId` | DELETE /api/DataTypes/attribute/{rootDataTypeId}/{attributeId} [DataTypes] - Permission required: DataModels.Update |
| `delete-datatypes-by-id` | `--id` | DELETE /api/DataTypes/{id} [DataTypes] - Permission required: DataModels.Delete |
| `delete-documenttemplate-by-id` | `--id` | DELETE /api/DocumentTemplate/{id} [DocumentTemplate] - Permission required: DocumentDesigner.Delete |
| `delete-form` | — | DELETE /api/Form [Form] - Permission required: FormInstance.Delete |
| `delete-form-by-id` | `--id` | DELETE /api/Form/{id} [Form] - Permission required: FormInstance.Delete |
| `delete-form-datastore-by-datastoreid-rows` | `--dataStoreId` | DELETE /api/Form/dataStore/{dataStoreId}/rows [FormDataStore] - Delete one or more data store rows for form instance operations. |
| `delete-form-signing-envelope-by-id` | `--id` | DELETE /api/form/signing/envelope/{id} [FormSigning] - Discard a DRAFT: it is deleted with its document (Remove document / Cancel signing). |
| `delete-form-signing-public-envelope-by-id` | `--id` | DELETE /api/form/signing/public/envelope/{id} [FormSigningPublic] - Discard the DRAFT: it is deleted, with its document and the signer's details. |
| `delete-formapplication-by-id` | `--id` | DELETE /api/FormApplication/{id} [FormApplication] - Permission required: FormTemplate.Delete |
| `delete-formtemplate-by-id` | `--id` | DELETE /api/FormTemplate/{id} [FormTemplate] - Permission required: FormTemplate.Delete |
| `delete-projects-by-id` | `--id` | DELETE /api/Projects/{id} [ProcessTemplate] - Permission required: ProcessDesigner.Delete |
| `delete-projects-by-processtemplateid-versions-by-versionid` | `--processTemplateId`, `--versionId` | DELETE /api/Projects/{processTemplateId}/versions/{versionId} [ProcessVersion] - Permission required: ProcessDesigner.Delete |
| `delete-projects-instances-by-id-dataretention` | `--id`, `--flowTemplateId` | DELETE /api/Projects/instances/{id}/dataRetention [ProcessInstance] - Permission required: ProcessInstance.Delete |
| `delete-schedule` | `--id` | Delete a schedule (DELETE /api/Schedules/{id}). |
| `delete-schedules-by-scheduleid` | `--scheduleId` | DELETE /api/Schedules/{scheduleId} [Schedules] - Permission required: Schedule.Delete |
| `delete-userpreferences` | — | DELETE /api/UserPreferences [UserPreferences] - Permission required: None |
| `delete-webhooks-by-webhookid` | `--webhookId` | DELETE /api/Webhooks/{webhookId} [Webhooks] - Permission required: Webhook.Delete |
| `delete-webhooks-by-webhookid-undo` | `--webhookId` | DELETE /api/Webhooks/{webhookId}/undo [Webhooks] - Permission required: Webhook.Update |
| `delete-webhooks-launch-by-id` | `--id` | DELETE /api/Webhooks/launch/{id} [WebhookLaunch] - Permission required: None |
| `delete-workspace-by-workspacetodelete` | `--workspaceToDelete` | DELETE /api/Workspace/{workspaceToDelete} [Workspace] - Permission required: MasterWorkspace.Delete |
| `delete-workspace-invite-by-id` | `--id` | DELETE /api/Workspace/invite/{id} [Workspace] - Permission required: Workspace.Update |

### document

| action | required args | what it does |
|---|---|---|
| `document-create` | — | Create a PROCESIO document from --config (format: tools/procesio/dto/document/description.md; schema: config.schema.json beside it).… |
| `document-delete` | `--id` | Delete a resource by id (DELETE /api/DocumentTemplate/{id}). |
| `document-edit` | `--id` | Edit a PROCESIO document (--id; format: tools/procesio/dto/document/description.md). DESIRED STATE: the --config you send REPLACES the whole definition. There… |
| `document-get` | `--id` | Get one resource by id (GET /api/DocumentTemplate/{id}). |
| `document-list` | — | List documents (GET /api/DocumentTemplate). |

### duplicate

| action | required args | what it does |
|---|---|---|
| `duplicate-process` | `--id` | Duplicate a process (POST /api/Projects/{id}/duplicate) and return the copy's id + designer URL (found by diffing the workspace's project list). The copy lands… |

### export

| action | required args | what it does |
|---|---|---|
| `export` | — | Export components to a .procesio file (Transport). Accepts names/ids/all per type; credentials excluded by default; --dry-run to preview the selection. |

### features

| action | required args | what it does |
|---|---|---|
| `features` | — | Which optional modules this environment has on (GET /api/Features): customActions, dataStore, forms, executionEnvironment. An installation can switch them off;… |

### file

| action | required args | what it does |
|---|---|---|
| `file-download` | — | Download a flow-instance file (Generate-Document output etc.) via the header-based GET /api/File/download. |

### flow

| action | required args | what it does |
|---|---|---|
| `flow-digest` | `--in` | Readable Markdown digest of flows: variable contract, nodes in execution order, each node's script/SQL/HTTP/subprocess parameters with variable and flow ids… |
| `flow-lint` | `--id` | Designer-layer 'Process Errors' lint on a live flow (the check that blocks designer SAVE, which POST /Projects/validate does NOT catch): stale subprocess… |

### form

| action | required args | what it does |
|---|---|---|
| `form-add-element` | `--id` | Add one or more controls to a LIVE form (authoring-config elements), splicing them into Data.elements AND the data model without regenerating what is already… |
| `form-create` | — | Create a PROCESIO form from --config (format: tools/procesio/dto/form/description.md; schema: config.schema.json beside it). build->validate->POST->re-GET.… |
| `form-delete` | `--id` | Delete a form template (DELETE /api/FormTemplate/{id}) and its public link. The form delete leaves the form's custom URL record behind (its slug stays taken… |
| `form-delete-element` | `--id`, `--element` | Remove one control from a LIVE form: out of Data.elements, out of the form's data model, and out of its container's own list - leaving every other element's id… |
| `form-delete-saved-statement` | `--form-id`, `--query-id` | Remove one saved Data Store query from a form (by id or name). Refused while an element event still runs it, unless --allow-referenced. Returns the removed… |
| `form-designer-save` | `--id` | Press Save (and, with --publish, Publish) on a live form in the Form Designer, the way a person does: opens the designer headless with the profile's own… |
| `form-digest` | `--in` | Readable Markdown digest of forms: structure tree, every element / form-level event, RUN_PROCESS input/output maps with form paths and process variables… |
| `form-duplicate` | `--id` | POST /api/FormTemplate/{id}/duplicate. |
| `form-edit` | `--id` | Edit a PROCESIO form (--id; format: tools/procesio/dto/form/description.md). DESIRED STATE: the --config you send REPLACES the whole definition. To ADD one… |
| `form-embed` | `--id` | Embed a form in another web page with the PROCESIO form SDK: checks the form can be embedded (public, published, enabled) and what the environment's form… |
| `form-get` | `--id` | Get one resource by id (GET /api/FormTemplate/{id}). |
| `form-get-code` | `--id` | Read a form's global CSS + JavaScript (decrypts Data.code). The answer carries a `note` on where that JavaScript runs (a sandbox iframe, not the page), and… |
| `form-get-element` | `--id`, `--element` | Read one element's configs from a live form (by its id, name or DOM id). |
| `form-get-element-events` | `--id`, `--element` | List one element's event handlers, by trigger. When one of them is a RUN_JAVASCRIPT script, the answer carries a `note` on where the script runs (a sandbox… |
| `form-get-queries` | `--form-id` | Read a form's saved Data Store queries (SQL, tag bindings, declared parameters, timeout) and which elements run each one. A query no event runs comes back… |
| `form-list` | — | List forms (GET /api/FormTemplate/all/basic). |
| `form-replica` | `--in` | Serve a local replica of a form that draws it from its own DTO and runs its REAL chains (FORM_LOAD, input/click/step triggers; RUN_JAVASCRIPT in a sandbox… |
| `form-run-saved-statement` | `--form-id`, `--query-id` | RUN one of a form's saved Data Store queries the way the form does (POST api/Form/dataStore/query/{id}). NOT read-only: the statement can be an INSERT, UPDATE… |
| `form-set-code` | `--id` | Set a form's global CSS + JavaScript in place (surgical: only Data.code changes; omitted side is preserved; returns the previous code). Reads the form back… |
| `form-set-element-chains` | `--id` | Rewrite the ORDERED event chains of one or more elements on a live form in ONE save (surgical: only the listed element triggers change). Each chain lists its… |
| `form-set-element-config` | `--id`, `--element` | Set one element's plain configs in place (surgical: only that element's config values change, ids preserved; returns the previous values). Event configs go… |
| `form-set-element-event` | `--id`, `--element`, `--on`, `--action` | Wire one element's trigger to RUN_PROCESS / RUN_JAVASCRIPT / RUN_DATA_STORE_OPERATION in place (surgical: only that element's event config changes). In a… |
| `form-set-saved-statement` | `--form-id` | Add or change ONE saved Data Store query of a form in place (surgical: the other queries and the form's content are untouched). Selects by --query-id, else by… |
| `form-signing-public-create` | `--form-id`, `--pdf`, `--first-name`, `--last-name` | Create a PUBLIC signing envelope for an outside signer (no PROCESIO account) on a public form's document-signing element: anonymous multipart POST… |
| `form-signing-public-send` | `--envelope-id`, `--submission-id` | Send a public envelope (POST .../public/envelope/{id}/send with the stored token): SENT, expires 14 days later, and only the token holder can sign. PROCESIO… |
| `form-signing-public-start` | `--form-id`, `--pdf`, `--first-name`, `--last-name` | Create, submit and send a public envelope in one call. Stops at the first failure with signing_incomplete, naming what it created and how to undo it, so a… |
| `form-signing-public-status` | `--envelope-id` | Read a public envelope with the owner's session (GET api/form/signing/envelope/{id}): status, sent/expires/completed dates, both SHA-256 hashes, signedFileId,… |
| `form-signing-public-submit` | `--envelope-id` | Attach a public envelope to a new submission of its form (anonymous POST api/Form naming the envelope in valueMap[<element uuid>]), which the send needs.… |
| `form-signing-public-void` | `--submission-id` | Void a public envelope by deleting its submission (DELETE api/Form/{id}, the owner's session): the only way to void a SENT envelope; a later sign answers 409,… |
| `form-signing-upload-document` | `--form-id`, `--file` | Store the PDF a document-signing form element asks people to sign (POST /api/form/signing/template-document, multipart) -> {fileId, name, pageCount}. With… |
| `form-update` | `--id` | Safely save an arbitrary change to a LIVE form: GET it, deep-merge a --data patch into its Data (and/or override --name/--status/--state/--is-private), then… |

### formprocess

| action | required args | what it does |
|---|---|---|
| `formprocess-bench` | `--form-id`, `--process-id` | Time a process through the FormProcess routes the way a page that calls processes from its own code does: publish, then a synchronous launch, N times… |

### get

| action | required args | what it does |
|---|---|---|
| `get-aat-messages-by-messageid` | `--messageId` | GET /api/aat/messages/{messageId} [AatMessages] - Status + result of one message — the console polls this while the AI works. |
| `get-aat-runs-by-runid` | `--runId` | GET /api/aat/runs/{runId} [AatRuns] - Progress of one run — status, current step, notes so far. |
| `get-aat-sessions` | — | GET /api/aat/sessions [AatSessions] - One page of this tenant's sessions, most recently updated first. |
| `get-aat-sessions-by-sessionid-messages` | `--sessionId` | GET /api/aat/sessions/{sessionId}/messages [AatSessions] - One page of a conversation's chat lines, oldest first. |
| `get-aat-settings-ai-credential` | — | GET /api/aat/settings/ai-credential [AatSettings] - The workspace's AI credential: which credential, never its secret. |
| `get-aat-settings-api-key` | — | GET /api/aat/settings/api-key [AatSettings] - The calling user's AI assistant API key: its name, never its value. |
| `get-aat-tool-credentials-by-templateid` | `--templateId` | GET /api/aat/tool-credentials/{templateId} [AatToolCredentials] - The caller's credentials of one template (its id or its parent's), with their secrets, as… |
| `get-actions` | — | GET /api/Actions [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-audit-history` | — | GET /api/Actions/audit-history [Actions] - Get one page of the audit history of the custom actions: the changes recorded for every custom action of the… |
| `get-actions-by-id` | `--id` | GET /api/Actions/{id} [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-category-by-category` | `--category` | GET /api/Actions/category/{category} [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-event-by-id` | `--id` | GET /api/Actions/event/{id} [Actions] - Permission required: ProcessDesigner.Update |
| `get-actions-folders` | — | GET /api/Actions/folders [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-folders-by-id` | `--id` | GET /api/Actions/folders/{id} [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-node` | — | GET /api/Actions/node [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-restricted` | — | GET /api/Actions/restricted [Actions] - Permission required: ProcessInstance.Read |
| `get-actions-templates-by-id` | `--id` | GET /api/Actions/templates/{id} [Actions] - Permission required: ProcessDesigner.Read |
| `get-actions-test-by-id` | `--id` | GET /api/Actions/test/{id} [Actions] - Permission required: ProcessDesigner.Update |
| `get-analytics-executionenvironment-concurrency` | — | GET /api/analytics/executionEnvironment/concurrency [Resources] - Permission required: MasterWorkspace.Read |
| `get-analytics-executionenvironment-topprocesses` | — | GET /api/analytics/executionEnvironment/topProcesses [Resources] - Permission required: MasterWorkspace.Read |
| `get-apikey` | — | GET /api/ApiKey [ApiKey] - Permission required: ApiKey.Read |
| `get-apikey-audit-history` | — | GET /api/ApiKey/audit-history [ApiKey] - Get one page of the audit history of the API keys: the changes recorded for every API key of the workspace |
| `get-apikeymaster-by-subworkspaceid` | `--subWorkspaceId` | GET /api/ApiKeyMaster/{subWorkspaceId} [ApiKeyMaster] - Permission required: MasterWorkspace.Read |
| `get-auditlog` | — | GET /api/AuditLog [EntityAudit] - Get one page of the workspace audit log, newest first. |
| `get-auditlog-export` | — | GET /api/AuditLog/export [EntityAudit] - Export a period of the workspace audit log as a CSV file. |
| `get-auditlog-settings` | — | GET /api/AuditLog/settings [EntityAudit] - Get the retention of the audit log and the export limits. |
| `get-auditlog-users` | — | GET /api/AuditLog/users [EntityAudit] - Get the users who have events in the workspace audit log. |
| `get-by-masterworkspaceurl-by-workspaceurl-by-entityurl` | `--masterWorkspaceUrl`, `--workspaceUrl`, `--entityUrl` | GET /{masterWorkspaceUrl}/{workspaceUrl}/{entityUrl} [CustomUrl] - Permission required: None |
| `get-by-tinyurl` | `--tinyUrl` | GET /{tinyUrl} [TinyUrlLaunch] |
| `get-credentials` | — | GET /api/Credentials [Credentials] - Permission required: Credentials.Read |
| `get-credentials-authorize-by-id` | `--id` | GET /api/Credentials/authorize/{id} [Credentials] - Permission required: Credentials.Update |
| `get-credentials-by-id` | `--id` | GET /api/Credentials/{id} [Credentials] - Permission required: Credentials.Read |
| `get-credentials-by-id-audit-history` | `--id` | GET /api/Credentials/{id}/audit-history [Credentials] - Get one page of the audit history of a credential: the changes recorded for it in the workspace |
| `get-credentials-by-id-restricted` | `--id` | GET /api/Credentials/{id}/restricted [Credentials] - Permission required: ProcessInstance.Read |
| `get-credentials-count` | — | GET /api/Credentials/count [Credentials] - Permission required: Credentials.Read |
| `get-credentials-list-by-typeid` | `--typeId` | GET /api/Credentials/list/{typeId} [Credentials] - Permission required: Credentials.Read |
| `get-credentials-list-by-typeid-count` | `--typeId` | GET /api/Credentials/list/{typeId}/count [Credentials] - Permission required: Credentials.Read |
| `get-credentials-list-by-typeid-restricted` | `--typeId` | GET /api/Credentials/list/{typeId}/restricted [Credentials] - Permission required: ProcessDesigner.Read |
| `get-credentials-types` | — | GET /api/Credentials/types [Credentials] - Permission required: Credentials.Read |
| `get-credentials-types-by-id` | `--id` | GET /api/Credentials/types/{id} [Credentials] - Permission required: Credentials.Read |
| `get-credentials-verbs-by-templateid` | `--templateId` | GET /api/Credentials/verbs/{templateId} [Credentials] - Permission required: None |
| `get-customurl-formtemplate-by-id` | `--id` | GET /api/CustomUrl/FormTemplate/{id} [CustomUrl] - Permission required: FormTemplate.Read |
| `get-customurl-masterworkspace` | — | GET /api/CustomUrl/MasterWorkspace [CustomUrl] - Permission required: MasterWorkspace.Read |
| `get-customurl-webhook-by-id` | `--id` | GET /api/CustomUrl/Webhook/{id} [CustomUrl] - Permission required: Webhook.Read |
| `get-customurl-workspace` | — | GET /api/CustomUrl/Workspace [CustomUrl] - Permission required: Workspace.Read |
| `get-customurl-workspace-master` | — | GET /api/CustomUrl/Workspace/master [CustomUrl] - Permission required: Workspace.Read |
| `get-datastore` | — | GET /api/DataStore [DataStore] - Get all data stores with pagination |
| `get-datastore-by-datastoreid-data-model` | `--dataStoreId` | GET /api/DataStore/{dataStoreId}/data-model [DataStore] - Get the internal data model associated with a data store |
| `get-datastore-by-datastoreid-export-download-by-jobid` | `--dataStoreId`, `--jobId` | GET /api/DataStore/{dataStoreId}/export-download/{jobId} [DataStore] - Download a completed CSV export job |
| `get-datastore-by-datastoreid-import-failures-by-jobid` | `--dataStoreId`, `--jobId` | GET /api/DataStore/{dataStoreId}/import-failures/{jobId} [DataStore] - Download failed rows for a completed CSV import job |
| `get-datastore-by-id` | `--id` | GET /api/DataStore/{id} [DataStore] - Get a data store by id |
| `get-datastore-by-id-audit-history` | `--id` | GET /api/DataStore/{id}/audit-history [DataStore] - Get one page of the audit history of a data store: the changes recorded for it in the workspace |
| `get-datastore-restricted` | — | GET /api/DataStore/restricted [DataStore] - Get all restricted data stores with pagination. Works signed in and anonymously: an anonymous caller is scoped by… |
| `get-datatypes` | — | GET /api/DataTypes [DataTypes] - Permission required: DataModels.Read |
| `get-datatypes-by-id-audit-history` | `--id` | GET /api/DataTypes/{id}/audit-history [DataTypes] - Get one page of the audit history of a data model: the changes recorded for it in the workspace |
| `get-datatypes-by-id-by-type` | `--id`, `--type` | GET /api/DataTypes/{id}/{type} [DataTypes] - Permission required: DataModels.Read |
| `get-datatypes-by-value` | `--value` | GET /api/DataTypes/{value} [DataTypes] - Permission required: DataModels.Read |
| `get-datatypes-count` | — | GET /api/DataTypes/count [DataTypes] - Permission required: DataModels.Read |
| `get-datatypes-primary` | — | GET /api/DataTypes/primary [DataTypes] - Permission required: None |
| `get-datatypes-primary-count` | — | GET /api/DataTypes/primary/count [DataTypes] - Permission required: None |
| `get-datatypes-procesio` | — | GET /api/DataTypes/procesio [DataTypes] - Permission required: None |
| `get-datatypes-procesio-count` | — | GET /api/DataTypes/procesio/count [DataTypes] - Permission required: None |
| `get-datatypes-restricted` | — | GET /api/DataTypes/restricted [DataTypes] - Permission required: None |
| `get-documenttemplate` | — | GET /api/DocumentTemplate [DocumentTemplate] - Permission required: DocumentDesigner.Read |
| `get-documenttemplate-by-id` | `--id` | GET /api/DocumentTemplate/{id} [DocumentTemplate] - Permission required: DocumentDesigner.Read |
| `get-documenttemplate-by-id-audit-history` | `--id` | GET /api/DocumentTemplate/{id}/audit-history [DocumentTemplate] - Get one page of the audit history of a document template: the changes recorded for it in the… |
| `get-documenttemplate-by-id-restricted` | `--id` | GET /api/DocumentTemplate/{id}/restricted [DocumentTemplate] - Permission required: ProcessInstance.Read |
| `get-documenttemplate-restricted` | — | GET /api/DocumentTemplate/restricted [DocumentTemplate] - Permission required: ProcessDesigner.Read |
| `get-features` | — | GET /api/Features [Features] - Get which optional features are active |
| `get-file-download` | — | GET /api/File/download [File] - Permission required: ProcessInstance.Read |
| `get-file-download-action-event` | — | GET /api/File/download/action-event [File] - Permission required: ProcessDesigner.Read |
| `get-file-download-schedule` | — | GET /api/File/download/schedule [File] - Permission required: Schedule.Read |
| `get-file-download-testaction` | — | GET /api/File/download/testAction [File] - Permission required: ProcessDesigner.Read |
| `get-form-assigned` | — | GET /api/Form/assigned [Form] - Permission required: FormInstance.Read |
| `get-form-by-id` | `--id` | GET /api/Form/{id} [Form] - Permission required: FormInstance.Read |
| `get-form-by-pid-all` | `--pid` | GET /api/Form/{pid}/all [Form] - Permission required: FormInstance.Read |
| `get-form-by-pid-count` | `--pid` | GET /api/Form/{pid}/count [Form] - Permission required: FormInstance.Read |
| `get-form-chain-by-chainid` | `--chainId` | GET /api/Form/chain/{chainId} [FormChain] - Permission required: FormInstance.Read |
| `get-form-chain-by-formtemplateid-all` | `--formTemplateId` | GET /api/Form/chain/{formTemplateId}/all [FormChain] - Permission required: FormInstance.Read |
| `get-form-download` | — | GET /api/Form/download [FileForm] - Permission required: FormInstance.Read |
| `get-form-signing-envelope-by-id` | `--id` | GET /api/form/signing/envelope/{id} [FormSigning] - Envelope with spots, parties, and derived effective status. |
| `get-form-signing-envelope-by-id-document` | `--id` | GET /api/form/signing/envelope/{id}/document [FormSigning] - Stream a document rendition: current (default), signed, source, or my-step - the caller's… |
| `get-form-signing-envelope-by-id-my-session` | `--id` | GET /api/form/signing/envelope/{id}/my-session [FormSigning] - The signer's scoped session view (marks first view). Party membership is the boundary. |
| `get-form-signing-public-envelope-by-id` | `--id` | GET /api/form/signing/public/envelope/{id} [FormSigningPublic] - Envelope with spots, its one party, and derived effective status. |
| `get-form-signing-public-envelope-by-id-document` | `--id` | GET /api/form/signing/public/envelope/{id}/document [FormSigningPublic] - Stream a rendition: current (default), signed, or source; my-step reads as current.… |
| `get-form-signing-public-envelope-by-id-my-session` | `--id` | GET /api/form/signing/public/envelope/{id}/my-session [FormSigningPublic] - The signer's session view (their own spots and turn). |
| `get-form-signing-public-template-document-by-workspaceid-by-formtemplateid-by-fileid` | `--workspaceId`, `--formTemplateId`, `--fileId` | GET /api/form/signing/public/template-document/{workspaceId}/{formTemplateId}/{fileId} [FormSigningPublic] - Stream the PDF the form's designer attached to its… |
| `get-form-signing-template-document-by-formtemplateid-by-fileid` | `--formTemplateId`, `--fileId` | GET /api/form/signing/template-document/{formTemplateId}/{fileId} [FormSigningTemplate] - Stream a template's signing document: one the form keeps as its… |
| `get-formapplication-all` | — | GET /api/FormApplication/all [FormApplication] - Permission required: FormTemplate.None |
| `get-formapplication-all-by-pid` | `--pid` | GET /api/FormApplication/all/{pid} [FormApplication] - Permission required: FormTemplate.None |
| `get-formapplication-all-filter` | — | GET /api/FormApplication/all/filter [FormApplication] - Permission required: FormTemplate.None |
| `get-formapplication-by-id` | `--id` | GET /api/FormApplication/{id} [FormApplication] - Permission required: FormTemplate.None |
| `get-formapplication-by-id-audit-history` | `--id` | GET /api/FormApplication/{id}/audit-history [FormApplication] - Get one page of the audit history of a form application: the changes recorded for it in the… |
| `get-formprocess-by-formtemplateid-by-processtemplateid` | `--formTemplateId`, `--processTemplateId` | GET /api/FormProcess/{formTemplateId}/{processTemplateId} [FormProcess] - Permission required: None |
| `get-formprocess-by-formtemplateid-by-processtemplateid-by-processinstanceid-variables` | `--formTemplateId`, `--processTemplateId`, `--processInstanceId` | GET /api/FormProcess/{formTemplateId}/{processTemplateId}/{processInstanceId}/variables [FormProcess] - Permission required: None |
| `get-formprocess-download` | — | GET /api/FormProcess/download [FileFormProcess] - Permission required: None |
| `get-formtemplate` | — | GET /api/FormTemplate [FormTemplate] - Permission required: FormTemplate.Read |
| `get-formtemplate-all-basic` | — | GET /api/FormTemplate/all/basic [FormTemplate] - Permission required: FormTemplate.None |
| `get-formtemplate-by-id` | `--id` | GET /api/FormTemplate/{id} [FormTemplate] - Permission required: FormTemplate.Read |
| `get-formtemplate-by-id-audit-history` | `--id` | GET /api/FormTemplate/{id}/audit-history [FormTemplate] - Get one page of the audit history of a form template: the changes recorded for it in the workspace |
| `get-formtemplate-by-workspaceid-by-id` | `--workspaceId`, `--id` | GET /api/FormTemplate/{workspaceId}/{id} [FormTemplate] - Permission required: None |
| `get-formtemplate-processtemplate-by-id` | `--id` | GET /api/FormTemplate/processTemplate/{id} [FormTemplate] - Permission required: FormTemplate.Read |
| `get-formtemplate-processtemplate-list` | — | GET /api/FormTemplate/processTemplate/list [FormTemplate] - Permission required: FormTemplate.Read |
| `get-instance-output` | `--id`, `--flow-template-id` | Get an instance's output (GET /api/Projects/instances/{id}/output). |
| `get-instance-status` | `--id`, `--flow-template-id` | Get an instance's status/variables (GET /api/Projects/instances/{id}/status). Drops isValid/description, which the platform does not fill on a run. |
| `get-notifications` | — | GET /api/Notifications [Notifications] - Permission required: None |
| `get-process` | `--id` | Get one process by id (GET /api/Projects/{id}). Answers the DRAFT, which is what an edit changes; --version active reads the version callers run, or a saved… |
| `get-process-payload` | `--id` | Get a process's input-variable payload shape for run-process. |
| `get-projects` | — | GET /api/Projects [ProcessTemplate] - Permission required: ProcessDesigner.Read |
| `get-projects-by-id` | `--id` | GET /api/Projects/{id} [ProcessTemplate] - Permission required: ProcessDesigner.Read |
| `get-projects-by-id-audit-history` | `--id` | GET /api/Projects/{id}/audit-history [ProcessTemplate] - Get one page of the audit history of a process: the changes recorded for it in the workspace |
| `get-projects-by-id-history` | `--id` | GET /api/Projects/{id}/history [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-by-id-instances` | `--id` | GET /api/Projects/{id}/instances [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-by-id-instances-by-instanceid-customresponse` | `--id`, `--instanceId` | GET /api/Projects/{id}/instances/{instanceId}/customResponse [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-by-id-instances-count` | `--id` | GET /api/Projects/{id}/instances/count [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-by-id-payload` | `--id` | GET /api/Projects/{id}/payload [ProcessTemplate] - Permission required: ProcessDesigner.Read |
| `get-projects-by-id-restricted` | `--id` | GET /api/Projects/{id}/restricted [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-by-id-restricted-schedules` | `--id` | GET /api/Projects/{id}/restricted/schedules [ProcessTemplate] - Permission required: Schedule.Read |
| `get-projects-by-id-used` | `--id` | GET /api/Projects/{id}/used [ProcessTemplate] - Permission required: ProcessDesigner.Read |
| `get-projects-by-processtemplateid-versions` | `--processTemplateId` | GET /api/Projects/{processTemplateId}/versions [ProcessVersion] - Permission required: None |
| `get-projects-by-processtemplateid-versions-by-versionid` | `--processTemplateId`, `--versionId` | GET /api/Projects/{processTemplateId}/versions/{versionId} [ProcessVersion] - Permission required: ProcessDesigner.Read |
| `get-projects-count` | — | GET /api/Projects/count [ProcessTemplate] - Permission required: ProcessDesigner.Read |
| `get-projects-instances-by-id-output` | `--id`, `--flowTemplateId` | GET /api/Projects/instances/{id}/output [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-instances-by-id-status` | `--id`, `--flowTemplateId` | GET /api/Projects/instances/{id}/status [ProcessInstance] - Permission required: ProcessInstance.Read |
| `get-projects-notifications-by-flowid` | `--flowId` | GET /api/Projects/notifications/{flowId} [ProcessTemplate] - Permission required: ProcessDesigner.Read |
| `get-projects-restricted-schedules` | — | GET /api/Projects/restricted/schedules [ProcessTemplate] - Permission required: Schedule.Read |
| `get-resources-analytics-instances-by-id-details` | `--id` | GET /api/Resources/analytics/instances/{id}/details [Resources] - Permission required: ProcessInstance.Read |
| `get-resources-analytics-processes` | — | GET /api/Resources/analytics/processes [Resources] - Permission required: ProcessDesigner.Read |
| `get-resources-analytics-processes-by-id-details` | `--id` | GET /api/Resources/analytics/processes/{id}/details [Resources] - Permission required: ProcessDesigner.Read |
| `get-resources-used` | — | GET /api/Resources/used [Resources] - Permission required: Workspace.Read |
| `get-resources-used-subworkspaces` | — | GET /api/Resources/used/subWorkspaces [Resources] - Permission required: Workspace.Read |
| `get-resourcetrackingconfig` | — | GET /api/ResourceTrackingConfig [ResourceTrackingConfig] - Permission required: Workspace.Read |
| `get-schedule` | `--id` | Get one schedule by id; use --redact-process-inputs for safe evidence. |
| `get-schedule-notifications` | `--id` | Get a schedule's notifications (GET /api/Schedules/notifications/{id}). |
| `get-schedules` | — | GET /api/Schedules [Schedules] - Permission required: Schedule.Read |
| `get-schedules-by-id-audit-history` | `--id` | GET /api/Schedules/{id}/audit-history [Schedules] - Get one page of the audit history of a schedule: the changes recorded for it in the workspace |
| `get-schedules-by-scheduleid` | `--scheduleId` | GET /api/Schedules/{scheduleId} [Schedules] - Permission required: Schedule.Read |
| `get-schedules-notifications-by-scheduleid` | `--scheduleId` | GET /api/Schedules/notifications/{scheduleId} [Schedules] - Permission required: Schedule.Read |
| `get-subscriptions` | — | GET /api/Subscriptions [Subscriptions] - Permission required: MasterWorkspace.Read |
| `get-subscriptions-by-subscriptionid` | `--subscriptionId` | GET /api/Subscriptions/{subscriptionId} [Subscriptions] - Permission required: MasterWorkspace.Read |
| `get-transport-export` | — | GET /api/Transport/export [Transport] - Permission required: Workspace.Admin |
| `get-userpermissions` | — | GET /api/UserPermissions [UserPermissions] - Permission required: None |
| `get-userpermissions-by-userid` | `--userId` | GET /api/UserPermissions/{userId} [UserPermissions] - Permission required: Workspace.Admin |
| `get-userpermissions-entities` | — | GET /api/UserPermissions/entities [UserPermissions] - Permission required: None |
| `get-userpermissions-roles` | — | GET /api/UserPermissions/roles [UserPermissions] - Permission required: None |
| `get-userpermissions-usertypes` | — | GET /api/UserPermissions/userTypes [UserPermissions] - Permission required: None |
| `get-userpermissions-workspace-by-workspaceid-default` | `--workspaceId` | GET /api/UserPermissions/workspace/{workspaceId}/default [UserPermissions] - Permission required: Workspace.Admin |
| `get-userpreferences` | — | GET /api/UserPreferences [UserPreferences] - Permission required: None |
| `get-users-me` | — | GET /api/Users/me [Users] - Permission required: None |
| `get-webhooks` | — | GET /api/Webhooks [Webhooks] - Permission required: Webhook.Read |
| `get-webhooks-by-id-audit-history` | `--id` | GET /api/Webhooks/{id}/audit-history [Webhooks] - Get one page of the audit history of a webhook: the changes recorded for it in the workspace |
| `get-webhooks-by-webhookid` | `--webhookId` | GET /api/Webhooks/{webhookId} [Webhooks] - Permission required: Webhook.Read |
| `get-webhooks-by-webhookid-used` | `--webhookId` | GET /api/Webhooks/{webhookId}/used [Webhooks] - Permission required: Webhook.Read |
| `get-webhooks-datamodels-by-webhookid` | `--webhookId` | GET /api/Webhooks/datamodels/{webhookId} [Webhooks] - Permission required: Webhook.Read |
| `get-webhooks-launch-by-id` | `--id` | GET /api/Webhooks/launch/{id} [WebhookLaunch] - Permission required: None |
| `get-workspace-by-parentid-otp` | `--parentId` | GET /api/Workspace/{parentId}/otp [Workspace] - Permission required: MasterWorkspace.Read |
| `get-workspace-by-parentid-subworkspaces` | `--parentId` | GET /api/Workspace/{parentId}/subworkspaces [Workspace] - Permission required: MasterWorkspace.Read |
| `get-workspace-by-parentid-subworkspaces-by-id` | `--parentId`, `--id` | GET /api/Workspace/{parentId}/subworkspaces/{id} [Workspace] - Permission required: MasterWorkspace.Read |
| `get-workspace-by-parentid-subworkspaces-limit` | `--parentId` | GET /api/Workspace/{parentId}/subworkspaces/limit [Workspace] - Permission required: MasterWorkspace.Read |
| `get-workspace-settings-default` | — | GET /api/Workspace/settings/default [Workspace] - Permission required: MasterWorkspace.Read |
| `get-workspace-users` | — | GET /api/Workspace/users [Workspace] - Permission required: Workspace.Write |
| `get-workspaces` | — | GET /api/Workspaces [Workspace] - Permission required: None |

### import

| action | required args | what it does |
|---|---|---|
| `import` | `--file` | Import components from a .procesio bundle (POST /api/Transport/import); mirrors export. |

### inspect

| action | required args | what it does |
|---|---|---|
| `inspect-flow` | `--in` | Structural summary of a flow: counts, action families, branches, subprocess calls, resources, variables, advisory smells. --in a file, raw JSON, or a live… |

### layout

| action | required args | what it does |
|---|---|---|
| `layout-flow` | `--in` | Recompute tidy canvas positions for a flow (deterministic). Writes positions back into a re-importable bundle (--out) or prints it. --in a file, raw JSON, or a… |
| `layout-report` | — | Engine-agnostic layout verification: readability report for a laid-out flow (hard issues + crossings, edge lengths, vertical rows, For-Each padding/size).… |
| `layout-resource-map` | `--in` | Position the cross-process (process→process) call graph from a bundle (offline). |

### list

| action | required args | what it does |
|---|---|---|
| `list-actions-catalog` | — | List the action/connector catalog (GET /api/Actions): compact by family. --template <name or actionId> for one action's input/output property labels (the names… |
| `list-api-keys` | — | List API keys in the workspace (GET /api/ApiKey). |
| `list-connection-names` | — | List the workspace's credentials as id, name and type only (GET /api/Credentials): which ones exist, for an action that takes the id of one. No property and no… |
| `list-connection-type-names` | — | List the credential types as id, name and type only (GET /api/Credentials/types). The properties of a type, which carry values, are not returned. |
| `list-connection-types` | — | List supported connection types (GET /api/Credentials/types). |
| `list-connections` | — | List stored connection credentials (GET /api/Credentials). |
| `list-credentials` | — | List stored credential profiles (names/types/workspaces only - no secrets). |
| `list-datatypes` | — | List data types (GET /api/DataTypes). |
| `list-endpoints` | — | Browse the bundled Swagger index of all PROCESIO endpoints. |
| `list-environments` | — | List known PROCESIO environments (URLs, default, bound credentials). |
| `list-instances` | `--id` | List a process's runs, live AND finished, newest first (GET /api/Projects/{id}/instances + /history, rows tagged source); --live-only reads live alone. |
| `list-processes` | — | List processes (GET /api/Projects). |
| `list-project-schedules` | `--id` | List a project's schedules (GET /api/Projects/{id}/restricted/schedules). |
| `list-schedules` | — | List schedules (GET /api/Schedules). |
| `list-subworkspaces` | `--parent-id` | List a master's sub-workspaces, active-only by default (--include-removed for soft-deleted). |
| `list-workspace-users` | — | List users in a workspace (GET /api/Workspace/users). |
| `list-workspaces` | — | List the caller's workspaces (GET /api/Workspaces, active-only). |

### login

| action | required args | what it does |
|---|---|---|
| `login` | — | Acquire (userpass) or confirm (apikey, bearer) authentication; caches the userpass session. |

### logout

| action | required args | what it does |
|---|---|---|
| `logout` | — | Clear the cached session cookies of a userpass profile. |

### node

| action | required args | what it does |
|---|---|---|
| `node-add-binding` | `--id`, `--node`, `--property` | Add bindings to ONE node parameter, optionally editing its text in the same write - the edit neither node-bind-var nor node-replace-text can make.… |
| `node-bind-var` | `--id`, `--node`, `--property`, `--bind` | Bind a process variable into one node parameter's value: set its variable[] so a <%N%> placeholder actually substitutes at runtime. --bind INDEX=variable… |
| `node-delete` | `--id`, `--node` | Delete ONE action from a live process and heal the graph: every port that pointed at it is re-pointed at its successor (or dropped when it has none) ->… |
| `node-edit-batch` | `--id` | Make SEVERAL node-parameter changes on a live process in ONE save: each change is a set (as node-set-param), a bind (as node-bind-var), an add-binding (as… |
| `node-insert` | `--id`, `--after`, `--action` | Insert ONE action into a live process immediately after another, rewiring the graph: the new node takes the anchor's successor and the anchor is repointed at… |
| `node-params` | `--id` | List a live process's nodes with each runtime parameter's designer label, current value, editability and bound variables (read-only). |
| `node-repair-designer` | `--id` | Repair a live process the designer cannot open (blank canvas, instance view will not draw): rebuild customData.configuration for every node that has none from… |
| `node-replace-text` | `--id`, `--node`, `--find`, `--replace` | Replace an EXACT literal in every string leaf of a node's runtime parameters AND designer settings on a live process - the safe way to reach a value nested… |
| `node-set-error-port` | `--id`, `--node` | Wire ONE node's error port to a handler action on a live process, so a fault routes instead of killing the run. Writes all THREE parts the engine needs (the… |
| `node-set-param` | `--id`, `--node`, `--property` | Surgically set ONE node parameter's literal text on a live process (an endpoint, timeout, SQL or script body) -> regenerate the designer layer from the runtime… |
| `node-set-query` | `--id`, `--node` | Replace a Query Store node's STATEMENT and its Data Store chips together on a live process, writing the SQL with the same {{ds:Store}} / {{col:Store.Column}}… |

### patch

| action | required args | what it does |
|---|---|---|
| `patch-actions-folders-rename` | — | PATCH /api/Actions/folders/rename [Actions] - Permission required: ProcessDesigner.Update |
| `patch-by-masterworkspaceurl-by-workspaceurl-by-entityurl` | `--masterWorkspaceUrl`, `--workspaceUrl`, `--entityUrl` | PATCH /{masterWorkspaceUrl}/{workspaceUrl}/{entityUrl} [CustomUrl] - Permission required: None |
| `patch-by-tinyurl` | `--tinyUrl` | PATCH /{tinyUrl} [TinyUrlLaunch] |
| `patch-datastore-by-datastoreid-column` | `--dataStoreId` | PATCH /api/DataStore/{dataStoreId}/column [DataStore] - Modify a column in a data store (rename, retype, or update constraints) |
| `patch-form-chain-by-chainid-by-forminstanceid` | `--chainId`, `--formInstanceId` | PATCH /api/Form/chain/{chainId}/{formInstanceId} [FormChain] - Permission required: FormInstance.Update |
| `patch-formapplication-by-id` | `--id` | PATCH /api/FormApplication/{id} [FormApplication] - Permission required: FormTemplate.Update |
| `patch-formtemplate-by-id` | `--id` | PATCH /api/FormTemplate/{id} [FormTemplate] - Permission required: FormTemplate.Update |
| `patch-notifications` | — | PATCH /api/Notifications [Notifications] - Permission required: None |
| `patch-projects-by-id-dataretention` | `--id` | PATCH /api/Projects/{id}/dataRetention [ProcessTemplate] - Permission required: ProcessDesigner.Update |
| `patch-projects-by-id-toggle-activation` | `--id` | PATCH /api/Projects/{id}/toggle-activation [ProcessTemplate] - Permission required: ProcessDesigner.Update |
| `patch-projects-by-processtemplateid-versions-by-versionid` | `--processTemplateId`, `--versionId` | PATCH /api/Projects/{processTemplateId}/versions/{versionId} [ProcessVersion] - Permission required: ProcessDesigner.Update |
| `patch-schedules-by-scheduleid-status` | `--scheduleId` | PATCH /api/Schedules/{scheduleId}/status [Schedules] - Permission required: Schedule.Update |
| `patch-webhooks-launch-by-id` | `--id` | PATCH /api/Webhooks/launch/{id} [WebhookLaunch] - Permission required: None |

### post

| action | required args | what it does |
|---|---|---|
| `post-aat-messages` | — | POST /api/aat/messages [AatMessages] - Send one chat turn to the assistant. Returns immediately with the message id to poll. |
| `post-aat-messages-by-messageid-cancel` | `--messageId` | POST /api/aat/messages/{messageId}/cancel [AatMessages] - Stop a turn that is running. |
| `post-aat-runs` | — | POST /api/aat/runs [AatRuns] - Start an autonomous run. Returns immediately with the run id to poll. |
| `post-aat-runs-by-runid-cancel` | `--runId` | POST /api/aat/runs/{runId}/cancel [AatRuns] - Stop a run: it closes so no further step is dispatched, and the step in flight is stopped. |
| `post-aat-settings-api-key` | — | POST /api/aat/settings/api-key [AatSettings] - Generate the calling user's AI assistant API key. It appears in the API keys list like any other key; its value… |
| `post-actions` | — | POST /api/Actions [Actions] - Permission required: CustomActions.Write |
| `post-actions-event` | — | POST /api/Actions/event [Actions] - Permission required: ProcessDesigner.Update |
| `post-actions-folders` | — | POST /api/Actions/folders [Actions] - Permission required: ProcessDesigner.Write |
| `post-actions-test` | — | POST /api/Actions/test [Actions] - Permission required: ProcessDesigner.Update |
| `post-apikey` | — | POST /api/ApiKey [ApiKey] - Permission required: ApiKey.Write |
| `post-authentication` | — | POST /api/Authentication [Authentication] - Permission required: None |
| `post-authentication-logout` | — | POST /api/Authentication/logOut [Authentication] - Permission required: None |
| `post-authentication-refreshtoken` | — | POST /api/Authentication/refreshToken [Authentication] - Permission required: None |
| `post-by-masterworkspaceurl-by-workspaceurl-by-entityurl` | `--masterWorkspaceUrl`, `--workspaceUrl`, `--entityUrl` | POST /{masterWorkspaceUrl}/{workspaceUrl}/{entityUrl} [CustomUrl] - Permission required: None |
| `post-by-tinyurl` | `--tinyUrl` | POST /{tinyUrl} [TinyUrlLaunch] |
| `post-credentials` | — | POST /api/Credentials [Credentials] - Permission required: Credentials.Write |
| `post-credentials-accesstoken-by-id` | `--id` | POST /api/Credentials/accessToken/{id} [Credentials] - Permission required: Credentials.Update |
| `post-credentials-test` | — | POST /api/Credentials/test [Credentials] - Permission required: Credentials.Update |
| `post-credentials-upload-by-credentialsid` | `--credentialsId` | POST /api/Credentials/upload/{credentialsId} [Credentials] - Permission required: Credentials.Update |
| `post-credentials-upload-test` | — | POST /api/Credentials/upload/test [Credentials] - Permission required: Credentials.Update |
| `post-customurl-formtemplate` | — | POST /api/CustomUrl/FormTemplate [CustomUrl] - Permission required: FormTemplate.Write |
| `post-customurl-masterworkspace` | — | POST /api/CustomUrl/MasterWorkspace [CustomUrl] - Permission required: MasterWorkspace.Write |
| `post-customurl-webhook` | — | POST /api/CustomUrl/Webhook [CustomUrl] - Permission required: Webhook.Write |
| `post-customurl-workspace` | — | POST /api/CustomUrl/Workspace [CustomUrl] - Permission required: Workspace.Write |
| `post-datastore` | — | POST /api/DataStore [DataStore] - Create a new data store |
| `post-datastore-by-datastoreid-export-start` | `--dataStoreId` | POST /api/DataStore/{dataStoreId}/export-start [DataStore] - Start a CSV export job for a data store |
| `post-datastore-by-datastoreid-import-start` | `--dataStoreId` | POST /api/DataStore/{dataStoreId}/import-start [DataStore] - Import CSV data into a data store |
| `post-datastore-by-datastoreid-rows` | `--dataStoreId` | POST /api/DataStore/{dataStoreId}/rows [DataStore] - Add one or more rows to a data store from the viewer |
| `post-datastore-by-datastoreid-rows-filter` | `--dataStoreId` | POST /api/DataStore/{dataStoreId}/rows/filter [DataStore] - Get paginated rows from a data store for the data viewer. The optional body carries a recursive… |
| `post-datastore-from-data-model` | — | POST /api/DataStore/from-data-model [DataStore] - Create a new data store from an existing data model. First-level primitive attributes become typed columns;… |
| `post-datastore-from-json` | — | POST /api/DataStore/from-json [DataStore] - Create a new data store by inferring its column schema from a JSON payload or URL. Top-level properties become… |
| `post-datatypes` | — | POST /api/DataTypes [DataTypes] - Permission required: DataModels.Write |
| `post-datatypes-attribute-by-rootdatatypeid` | `--rootDataTypeId` | POST /api/DataTypes/attribute/{rootDataTypeId} [DataTypes] - Permission required: DataModels.Update |
| `post-datatypes-changetopublic` | — | POST /api/DataTypes/changeToPublic [DataTypes] - Permission required: DataModels.Write |
| `post-datatypes-clone` | — | POST /api/DataTypes/clone [DataTypes] - Permission required: DataModels.Write |
| `post-datatypes-generate` | — | POST /api/DataTypes/generate [DataTypes] - Permission required: DataModels.Write |
| `post-datatypes-generate-file` | — | POST /api/DataTypes/generate/file [DataTypes] - Permission required: DataModels.Write |
| `post-datatypes-private` | — | POST /api/DataTypes/private [DataTypes] - Permission required: DataModels.Write |
| `post-debugger-instances-by-id-operation` | `--id` | POST /api/Debugger/instances/{id}/operation [Debugger] - Permission required: ProcessInstance.Write |
| `post-documenttemplate` | — | POST /api/DocumentTemplate [DocumentTemplate] - Permission required: DocumentDesigner.Write |
| `post-file-upload-action-event` | — | POST /api/File/upload/action-event [File] - Permission required: ProcessDesigner.Update |
| `post-file-upload-flow` | — | POST /api/File/upload/flow [File] - Permission required: ProcessInstance.Write |
| `post-file-upload-schedule` | — | POST /api/File/upload/schedule [File] - Permission required: Schedule.Write |
| `post-file-upload-testaction` | — | POST /api/File/upload/testAction [File] - Permission required: ProcessDesigner.Update |
| `post-form` | — | POST /api/Form [Form] - Permission required: None |
| `post-form-datastore-by-datastoreid-rows` | `--dataStoreId` | POST /api/Form/dataStore/{dataStoreId}/rows [FormDataStore] - Add one or more rows to a data store for form instance operations. |
| `post-form-datastore-by-datastoreid-rows-filter` | `--dataStoreId` | POST /api/Form/dataStore/{dataStoreId}/rows/filter [FormDataStore] - Get paginated rows from a data store for form instance operations. The optional body… |
| `post-form-datastore-query-by-queryid` | `--queryId` | POST /api/Form/dataStore/query/{queryId} [FormDataStore] - Run a Data Store query saved with the form template, for form instance operations. |
| `post-form-signing-envelope` | — | POST /api/form/signing/envelope [FormSigning] - Create a signing envelope from a PDF dropped into a form's signing element. |
| `post-form-signing-envelope-by-id-my-session-decline` | `--id` | POST /api/form/signing/envelope/{id}/my-session/decline [FormSigning] - Decline signing; the envelope stops circulating and the sender is notified. |
| `post-form-signing-envelope-by-id-my-session-sign` | `--id` | POST /api/form/signing/envelope/{id}/my-session/sign [FormSigning] - Sign: applies the adopted signature to every spot assigned to the caller. A caller the… |
| `post-form-signing-envelope-by-id-send` | `--id` | POST /api/form/signing/envelope/{id}/send [FormSigning] - Send for signing: freezes spots/parties, activates the first order group, dispatches emails. With no… |
| `post-form-signing-envelope-from-template` | — | POST /api/form/signing/envelope/from-template [FormSigning] - Create the signing envelope of the designer's document of a form's signing element, seeded with… |
| `post-form-signing-public-envelope` | — | POST /api/form/signing/public/envelope [FormSigningPublic] - Create the envelope from the PDF the form's signing element holds; returns the access token once. |
| `post-form-signing-public-envelope-by-id-my-session-sign` | `--id` | POST /api/form/signing/public/envelope/{id}/my-session/sign [FormSigningPublic] - Sign: applies the drawn signature to every spot of the signer, who places… |
| `post-form-signing-public-envelope-by-id-send` | `--id` | POST /api/form/signing/public/envelope/{id}/send [FormSigningPublic] - Send after the public submit, bound to the instance it created (of this envelope's form… |
| `post-form-signing-public-envelope-from-template` | — | POST /api/form/signing/public/envelope/from-template [FormSigningPublic] - Create the envelope of the designer's document of the form's signing element, with… |
| `post-form-signing-template-document` | — | POST /api/form/signing/template-document [FormSigningTemplate] - Store the designer's PDF for a signing element of the form template. |
| `post-form-upload` | — | POST /api/Form/upload [FileForm] - Permission required: None |
| `post-formapplication` | — | POST /api/FormApplication [FormApplication] - Permission required: FormTemplate.Write |
| `post-formprocess-by-formtemplateid-by-flowinstanceid-upload` | `--formTemplateId`, `--flowInstanceId` | POST /api/FormProcess/{formTemplateId}/{flowInstanceId}/upload [FileFormProcess] - Permission required: None |
| `post-formprocess-by-formtemplateid-by-processtemplateid-launch` | `--formTemplateId`, `--processTemplateId` | POST /api/FormProcess/{formTemplateId}/{processTemplateId}/launch [FormProcess] - Permission required: None |
| `post-formprocess-by-formtemplateid-by-processtemplateid-publish` | `--formTemplateId`, `--processTemplateId` | POST /api/FormProcess/{formTemplateId}/{processTemplateId}/publish [FormProcess] - Permission required: None |
| `post-formtemplate` | — | POST /api/FormTemplate [FormTemplate] - Permission required: FormTemplate.Write |
| `post-formtemplate-by-id-duplicate` | `--id` | POST /api/FormTemplate/{id}/duplicate [FormTemplate] - Permission required: FormTemplate.Write |
| `post-projects` | — | POST /api/Projects [ProcessTemplate] - Permission required: ProcessDesigner.Write |
| `post-projects-by-id-duplicate` | `--id` | POST /api/Projects/{id}/duplicate [ProcessTemplate] - Permission required: ProcessDesigner.Write |
| `post-projects-by-id-instances-publish` | `--id` | POST /api/Projects/{id}/instances/publish [ProcessInstance] - Permission required: ProcessInstance.Write |
| `post-projects-by-id-run` | `--id` | POST /api/Projects/{id}/run [ProcessInstance] - Permission required: ProcessInstance.Write |
| `post-projects-by-processtemplateid-instances-publish-by-versionid` | `--processTemplateId`, `--versionId` | POST /api/Projects/{processTemplateId}/instances/publish/{versionId} [ProcessInstance] - Publish a chosen version of the process to new runtime instance. The… |
| `post-projects-by-processtemplateid-versions` | `--processTemplateId` | POST /api/Projects/{processTemplateId}/versions [ProcessVersion] - Permission required: ProcessDesigner.Update |
| `post-projects-by-processtemplateid-versions-by-versionid-restore` | `--processTemplateId`, `--versionId` | POST /api/Projects/{processTemplateId}/versions/{versionId}/restore [ProcessVersion] - Permission required: ProcessDesigner.Update |
| `post-projects-by-processtemplateid-versions-by-versionid-set-active` | `--processTemplateId`, `--versionId` | POST /api/Projects/{processTemplateId}/versions/{versionId}/set-active [ProcessVersion] - Permission required: ProcessDesigner.Update |
| `post-projects-instances-by-id-launch` | `--id` | POST /api/Projects/instances/{id}/launch [ProcessInstance] - Permission required: ProcessInstance.Write |
| `post-projects-instances-by-id-stop` | `--id`, `--flowTemplateId` | POST /api/Projects/instances/{id}/stop [ProcessInstance] - Permission required: ProcessInstance.Update |
| `post-projects-notifications` | — | POST /api/Projects/notifications [ProcessTemplate] - Permission required: ProcessDesigner.Update |
| `post-projects-validate` | — | POST /api/Projects/validate [ProcessTemplate] - Permission required: ProcessDesigner.Update |
| `post-schedules` | — | POST /api/Schedules [Schedules] - Permission required: Schedule.Write |
| `post-schedules-notifications` | — | POST /api/Schedules/notifications [Schedules] - Permission required: Schedule.Update |
| `post-schedules-validate-crontab` | — | POST /api/Schedules/validate-crontab [Schedules] - Validate a crontab expression and preview its next occurrences |
| `post-subscriptions-refund-by-id` | `--id` | POST /api/Subscriptions/refund/{id} [Subscriptions] - Permission required: MasterWorkspace.Admin |
| `post-subscriptions-renew-by-id-by-state` | `--id`, `--state` | POST /api/Subscriptions/renew/{id}/{state} [Subscriptions] - Permission required: MasterWorkspace.Admin |
| `post-transport-export-entities` | — | POST /api/Transport/export-entities [Transport] - Permission required: Workspace.Admin |
| `post-transport-import` | — | POST /api/Transport/import [Transport] - Permission required: Workspace.Admin |
| `post-userpreferences` | — | POST /api/UserPreferences [UserPreferences] - Permission required: None |
| `post-users` | — | POST /api/Users [Users] - Permission required: None |
| `post-users-otp-setup` | — | POST /api/Users/otp/setup [Users] - Permission required: None |
| `post-users-password-change` | — | POST /api/Users/password/change [Users] - Permission required: None |
| `post-users-password-forgot` | — | POST /api/Users/password/forgot [Users] - Permission required: None |
| `post-users-password-update` | — | POST /api/Users/password/update [Users] - Permission required: None |
| `post-users-refer-friend` | — | POST /api/Users/refer-friend [Users] - Permission required: None |
| `post-users-resendtoken` | — | POST /api/Users/resendToken [Users] - Permission required: None |
| `post-webhooks` | — | POST /api/Webhooks [Webhooks] - Permission required: Webhook.Write |
| `post-webhooks-generate-data` | — | POST /api/Webhooks/generate-data [Webhooks] - Permission required: Webhook.Write |
| `post-webhooks-launch-by-id` | `--id` | POST /api/Webhooks/launch/{id} [WebhookLaunch] - Permission required: None |
| `post-webhooks-listen` | — | POST /api/Webhooks/listen [Webhooks] - Permission required: Webhook.Update |
| `post-workspace` | — | POST /api/Workspace [Workspace] - Permission required: MasterWorkspace.Create |
| `post-workspace-invite` | — | POST /api/Workspace/invite [Workspace] - Permission required: Workspace.Write |
| `post-workspace-transfer-ownership-by-coownerid` | `--coOwnerId` | POST /api/Workspace/transfer-ownership/{coOwnerId} [Workspace] - Permission required: MasterWorkspace.Update |

### process

| action | required args | what it does |
|---|---|---|
| `process-callers` | `--id` | Who starts this process: forms (element, trigger, sync) and processes (Call / Trigger Subprocess), other places that mention its id or call one of its… |
| `process-create` | — | Create a PROCESIO process from --config (format: tools/procesio/dto/process/description.md; schema: config.schema.json beside it).… |
| `process-delete` | `--id` | Delete a resource by id (DELETE /api/Projects/{id}). |
| `process-docs` | `--id` | Read a process's DOCUMENTED INTENT: its purpose (description), each action's purpose in it (customData.description; a template's stock caption counts as… |
| `process-edit` | `--id` | Edit a PROCESIO process (--id; format: tools/procesio/dto/process/description.md). DESIRED STATE: the --config you send REPLACES the whole definition. There is… |
| `process-fe-validate` | `--id` | Front-end (designer-layer) 'Process Errors' validation on a live process — the client-side check that BLOCKS designer Save but which POST… |
| `process-rename` | `--id`, `--title` | Rename a live process (its title) -> validate + flow-lint -> PUT. The title is cosmetic (wiring is by id), so this is the safe way to give a '... (Copy)' from… |
| `process-screenshot` | `--id`, `--out` | Screenshot a live process in the Process Designer, as a person sees it: opens the designer headless with the profile's own sign-in (a userpass profile; no… |
| `process-toggle-activation` | `--id`, `--state` | Activate or deactivate a process (PATCH /api/Projects/{id}/toggle-activation). --state true|false is REQUIRED: despite its name the endpoint is a setter, and… |
| `process-validate` | `--id` | Validate a process with PROCESIO's own validator (POST /api/Projects/validate). |
| `process-version-activate` | `--id`, `--version` | Make a saved version the active one. Every form, webhook, schedule, parent process and plain run starts it from then on, so ask the owner before using it on a… |
| `process-version-delete` | `--id`, `--version` | Delete a saved version for good. The active version cannot be deleted. |
| `process-version-list` | `--id` | List the saved versions of a process and which one is active, meaning the one every form, webhook, schedule, parent process and plain run starts. With none… |
| `process-version-rename` | `--id`, `--version` | Change the name or the description of a saved version. |
| `process-version-restore` | `--id`, `--version` | Write a saved version over the draft, to go on editing from it. Refused when the draft holds changes that no saved version has, unless --discard-draft. What… |
| `process-version-save` | `--id` | Save the draft of a process as a new version (--name, --description). The draft must be valid. Callers do not run it until process-version-activate. At most 20… |

### put

| action | required args | what it does |
|---|---|---|
| `put-aat-settings-ai-credential` | — | PUT /api/aat/settings/ai-credential [AatSettings] - Choose the workspace's AI credential (an AI OpenAI Compatible credential of this workspace). |
| `put-apikey-by-id-label` | `--id` | PUT /api/ApiKey/{id}/label [ApiKey] - Permission required: ApiKey.Update |
| `put-apikeymaster-by-subworkspaceid-by-id-label` | `--subWorkspaceId`, `--id` | PUT /api/ApiKeyMaster/{subWorkspaceId}/{id}/label [ApiKeyMaster] - Permission required: MasterWorkspace.Update |
| `put-by-masterworkspaceurl-by-workspaceurl-by-entityurl` | `--masterWorkspaceUrl`, `--workspaceUrl`, `--entityUrl` | PUT /{masterWorkspaceUrl}/{workspaceUrl}/{entityUrl} [CustomUrl] - Permission required: None |
| `put-by-tinyurl` | `--tinyUrl` | PUT /{tinyUrl} [TinyUrlLaunch] |
| `put-credentials` | — | PUT /api/Credentials [Credentials] - Permission required: Credentials.Update |
| `put-customurl-formtemplate` | — | PUT /api/CustomUrl/FormTemplate [CustomUrl] - Permission required: FormTemplate.Update |
| `put-customurl-masterworkspace` | — | PUT /api/CustomUrl/MasterWorkspace [CustomUrl] - Permission required: MasterWorkspace.Update |
| `put-customurl-webhook` | — | PUT /api/CustomUrl/Webhook [CustomUrl] - Permission required: Webhook.Update |
| `put-customurl-workspace` | — | PUT /api/CustomUrl/Workspace [CustomUrl] - Permission required: Workspace.Update |
| `put-datastore` | — | PUT /api/DataStore [DataStore] - Update an existing data store |
| `put-datastore-by-datastoreid-rows` | `--dataStoreId` | PUT /api/DataStore/{dataStoreId}/rows [DataStore] - Update rows in a data store from the viewer |
| `put-datatypes` | — | PUT /api/DataTypes [DataTypes] - Permission required: DataModels.Update |
| `put-datatypes-attribute-by-rootdatatypeid` | `--rootDataTypeId` | PUT /api/DataTypes/attribute/{rootDataTypeId} [DataTypes] - Permission required: DataModels.Update |
| `put-debugger-instances-by-id-variables` | `--id` | PUT /api/Debugger/instances/{id}/variables [Debugger] - Permission required: ProcessInstance.Write |
| `put-documenttemplate` | — | PUT /api/DocumentTemplate [DocumentTemplate] - Permission required: DocumentDesigner.Update |
| `put-form` | — | PUT /api/Form [Form] - Permission required: None |
| `put-form-datastore-by-datastoreid-rows` | `--dataStoreId` | PUT /api/Form/dataStore/{dataStoreId}/rows [FormDataStore] - Update a single data store row for form instance operations. |
| `put-form-signing-envelope-by-id` | `--id` | PUT /api/form/signing/envelope/{id} [FormSigning] - DRAFT-only update of spots, signers, and order (echo RowVersion from the last read). |
| `put-form-signing-public-envelope-by-id` | `--id` | PUT /api/form/signing/public/envelope/{id} [FormSigningPublic] - DRAFT-only update of the signer's own spots (parties in the payload are ignored). |
| `put-formapplication` | — | PUT /api/FormApplication [FormApplication] - Permission required: FormTemplate.Update |
| `put-formtemplate` | — | PUT /api/FormTemplate [FormTemplate] - Permission required: FormTemplate.Update |
| `put-projects` | — | Update a process (PUT /api/Projects). Reports HTTP status/elapsed and WARNS on an empty-body success (which can silently not persist). |
| `put-projects-put` | — | PUT /api/Projects [ProcessTemplate] - Permission required: ProcessDesigner.Update |
| `put-resourcetrackingconfig-toggle-by-enabled` | `--enabled` | PUT /api/ResourceTrackingConfig/toggle/{enabled} [ResourceTrackingConfig] - Permission required: Workspace.Admin |
| `put-schedules` | — | PUT /api/Schedules [Schedules] - Permission required: Schedule.Update |
| `put-userpermissions-by-userid` | `--userId` | PUT /api/UserPermissions/{userId} [UserPermissions] - Permission required: Workspace.Admin |
| `put-users-details` | — | PUT /api/Users/details [Users] - Permission required: None |
| `put-webhooks` | — | PUT /api/Webhooks [Webhooks] - Permission required: Webhook.Update |
| `put-webhooks-launch-by-id` | `--id` | PUT /api/Webhooks/launch/{id} [WebhookLaunch] - Permission required: None |
| `put-workspace` | — | PUT /api/Workspace [Workspace] - Permission required: MasterWorkspace.Update |
| `put-workspace-by-parentid-otp` | `--parentId` | PUT /api/Workspace/{parentId}/otp [Workspace] - Permission required: MasterWorkspace.Update |

### read

| action | required args | what it does |
|---|---|---|
| `read-flow-graph` | `--in` | Parse a .procesio export/flow into a node/edge graph model. --in a file, raw JSON, or a live process id. --resource-map for the cross-process graph. |

### relayout

| action | required args | what it does |
|---|---|---|
| `relayout-process` | `--id` | Re-lay-out a LIVE process in place: read the flow, run the auto-layout engine (LAYOUT_ENGINE env: legacy default / elk), validate, and save back (PUT… |

### remove

| action | required args | what it does |
|---|---|---|
| `remove-credential` | `--name` | Delete a credential profile and its cached token. |
| `remove-environment` | `--name` | Remove a user-defined environment (built-in Internal-* cannot be removed). |

### rename

| action | required args | what it does |
|---|---|---|
| `rename-actions` | `--id` | Rename a LIVE process's canvas actions in bulk from an id → name map (--map JSON or --map-file), setting BOTH ActionName and CustomData.name; validates, then… |

### repair

| action | required args | what it does |
|---|---|---|
| `repair-datastore-mapper` | `--in` | Repair a .procesio pack whose Data Store mapper the export re-spelled into the refused `document`/`process` form (offline). An imported process carrying the… |

### request

| action | required args | what it does |
|---|---|---|
| `request` | `--path` | Call ANY Web-API endpoint: --method --path [--query JSON] [--body JSON]. |

### run

| action | required args | what it does |
|---|---|---|
| `run-form-with-files` | `--form-id`, `--process-id` | Submit a form the way a browser does: publish -> upload files -> launch -> read variables, through the public FormProcess endpoints. Proves the form's own… |
| `run-process` | `--id` | Run a process (POST /api/Projects/{id}/run). Async by default: returns only an instanceId; add --synchronous to wait and get the outputs. Runs what every… |
| `run-process-with-file` | `--id` | Run a process that takes File input variable(s): publish -> upload bytes -> launch -> poll -> output. --file VARNAME=PATH (repeatable). |

### server

| action | required args | what it does |
|---|---|---|
| `server-build` | — | Which Web-Api build this environment runs (GET /health, anonymous): the version and the commit, which is the release tag's commit in the Web-Api repository.… |

### set

| action | required args | what it does |
|---|---|---|
| `set-default` | `--name` | Set the default profile used when --profile is omitted. |
| `set-environment` | `--name` | Switch the default environment (e.g. to Main-QA); persists the choice. |
| `set-schedule-notifications` | `--payload` | Set a schedule's notifications (POST /api/Schedules/notifications) from a JSON --payload. |
| `set-schedule-status` | `--id`, `--active` | Enable/disable a schedule (PATCH /api/Schedules/{id}/status --active true|false), then read it back: returns active, applied and nextDate. |

### show

| action | required args | what it does |
|---|---|---|
| `show-credential` | `--name` | Show one profile's non-secret fields (secrets shown only as has_*). |
| `show-environment` | `--name` | Show one environment's URLs, default flag, and bound credentials. |

### sql

| action | required args | what it does |
|---|---|---|
| `sql-convert` | `--id`, `--node`, `--to` | Move one SQL node between the Execute Command and Execute Query families (--to) and optionally rebind its Output (--output-variable); validate + flow-lint then… |
| `sql-parameterize` | `--id` | Convert inline N'<%N%>' SQL nodes to safe named-@param binding (--node or --all); validate then PUT (--dry-run to preview). A save that ADDS a blocking finding… |
| `sql-scan` | `--id` | List a process's SQL Server actions (Execute Query/Command) with inline-vs-parameterized status. |

### stop

| action | required args | what it does |
|---|---|---|
| `stop-instance` | `--id`, `--flow-template-id` | Stop a running instance (POST /api/Projects/instances/{id}/stop). |

### strip

| action | required args | what it does |
|---|---|---|
| `strip-webhook-bindings` | `--in` | Strip webhook bindings from a .procesio pack (offline). A binding lives in the process definition, so it TRAVELS - and the launch endpoint is anonymous, so the… |

### ui

| action | required args | what it does |
|---|---|---|
| `ui-screenshot` | `--path`, `--out` | Screenshot any page of the PROCESIO app as a signed-in person sees it (the Document Designer with a template open, the Form Designer, a list or details page):… |

### update

| action | required args | what it does |
|---|---|---|
| `update-schedule` | `--payload` | Update a schedule (PUT /api/Schedules) from a JSON --payload; --cron/--timezone sets a crontab recurrence. |

### usage

| action | required args | what it does |
|---|---|---|
| `usage-guide` | — | Regenerate PROCESIO-USAGE-GUIDE.md from the rules the notes in this folder mark with a warning sign (offline, deterministic). The guide carries the rule and a… |

### validate

| action | required args | what it does |
|---|---|---|
| `validate-crontab` | `--cron` | Preview a crontab expression's next occurrences (POST /api/Schedules/validate-crontab). |

### variable

| action | required args | what it does |
|---|---|---|
| `variable-add` | `--id`, `--name`, `--data-type`, `--direction` | Add ONE variable to a live process (name, data type, direction) -> validate + flow-lint -> PUT. Safe for existing wiring: everything else addresses variables… |
| `variable-delete` | `--id`, `--variable` | Remove ONE variable from a live process -> validate + flow-lint -> PUT. REFUSES while anything still references it - a node parameter bind, a source inside a… |
| `variable-set-default` | `--id`, `--variable` | Set (or --clear) one variable's defaultValue on a live process -> validate + flow-lint -> PUT. This is how an input stops being something the caller must… |
| `variable-set-required` | `--id`, `--variable`, `--required` | Set or clear one INPUT variable's isRequired flag on a live process -> validate + flow-lint -> PUT. Clearing it is allowed outright (no existing caller… |
| `variable-set-type` | `--id`, `--variable`, `--data-type` | Retype one variable of a live process (dataType, optionally isList) -> validate + flow-lint -> PUT. Refuses an input/output variable without… |

### verify

| action | required args | what it does |
|---|---|---|
| `verify-layout` | — | Simulate the designer's rendering of a flow's positions and report problems (container children outside their frame, node overlaps). Counts `containers` (For… |

### webhook

| action | required args | what it does |
|---|---|---|
| `webhook-create` | — | Create a PROCESIO webhook from --config (format: tools/procesio/dto/webhook/description.md; schema: config.schema.json beside it).… |
| `webhook-delete` | `--id` | Delete a resource by id (DELETE /api/Webhooks/{id}). |
| `webhook-edit` | `--id` | Edit a PROCESIO webhook (--id; format: tools/procesio/dto/webhook/description.md). DESIRED STATE: the --config you send REPLACES the whole definition - send… |
| `webhook-get` | `--id` | Get one resource by id (GET /api/Webhooks/{id}). |
| `webhook-launch` | `--id` | Fire a webhook-triggered process with a payload (POST /api/Webhooks/launch/{id}). |

### workspace

| action | required args | what it does |
|---|---|---|
| `workspace-docs` | — | Documented intent across a WORKSPACE: every process with its purpose, areas, documentation coverage and gaps (--details adds every action's purpose;… |
| `workspace-dump` | `--out` | Write every process and form of the workspace as raw JSON files (plus each schedule's target process, without its stored inputs) under --out, for an offline… |

---

Generated from `tools/procesio/tool.yaml` by `scripts/build-tool-skill.py`. Do not edit by hand — change the manifest and regenerate.
