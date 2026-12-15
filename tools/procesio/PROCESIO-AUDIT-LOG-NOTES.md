# PROCESIO Entity Audit Log: API notes

Web-Api records an audit event for each change of a workspace entity and exposes read and export routes (epic PRC-4668, Web-Api v3.4.0, v3.5.0). Tool actions: `audit-log`, `audit-history`, `audit-export`, `audit-settings`, `audit-users` (handlers/audit.py).

How this was established: the route and permission tables, enums, zones and limits below were read in the released Web-Api source (tag v3.5.0, its `.features/entity-audit-log.md`). Items marked "measured" were run live against a team workspace on a dev installation (read-only calls). Where the two disagreed, the live answer is stated.

The log exists only in a team workspace. The personal workspace writes no event and every route answers 400 1014. No event is written for an anonymous caller or an AAT turn token. A failed audit write never fails the operation.

## Routes (15, all GET)

Common query: `pageNumber` (from 1); `pageItemCount` (maximum 100: 0, a negative number or anything above 100 is read as 100, never as "all"); `operation`; `dateFrom` inclusive and `dateTo` exclusive; `targetWorkspace`. Newest first. A page past the end answers the LAST page again: this is the shared Web-Api list rule, not a defect; page by `ceil(totalItemCount / pageItemCount)`.

Workspace level (permission Workspace.Write, the same as the Users page):

| Route | Notes |
|---|---|
| `api/AuditLog` | whole log; extra filters `userId`, `entityType` (name), `correlationId` (guid). Plain page `{totalItemCount, pageNumber, pageItemCount, pageItems[]}` |
| `api/AuditLog/settings` | `{retentionDays, exportMaxDays, exportMaxRows}`. Read it, never hard-code it: released default `exportMaxRows` is 1,000,000 (measured: 90 / 30 / 1000000) |
| `api/AuditLog/users` | `[{userId, userDisplayName}]`, not paged, former members included |
| `api/AuditLog/export` | CSV, see below |

Per-resource history (permission: Read on that resource type; a feature flag gates some). Answer is the page plus a top-level `retentionDays`. An id with no events answers an empty page with 200, never 404.

| Route | Entity | Needs |
|---|---|---|
| `api/Projects/{id}/audit-history` | Process (version events carry zone "Version N") | ProcessDesigner.Read |
| `api/Schedules/{id}/audit-history` | Schedule | Schedule.Read |
| `api/Webhooks/{id}/audit-history` | Webhook | Webhook.Read |
| `api/FormTemplate/{id}/audit-history` | FormTemplate | FormTemplate.Read, flag Forms |
| `api/FormApplication/{id}/audit-history` | FormApplication | FormTemplate.Read, flag Forms |
| `api/DocumentTemplate/{id}/audit-history` | DocumentTemplate | DocumentDesigner.Read |
| `api/Credentials/{id}/audit-history` | Credential | Credentials.Read |
| `api/DataTypes/{id}/audit-history` | DataModel (controller name differs from the entity) | DataModels.Read |
| `api/DataStore/{id}/audit-history` | DataStore | DataStoreSchema.Read, flag DataStore |
| `api/Actions/audit-history` | every CustomAction event, no id | CustomActions.Read, takes `userId` |
| `api/ApiKey/audit-history` | every ApiKey event, no id | ApiKey.Read, takes `userId`; called with an API key it answers 401 |

Only the two type-wide routes take `userId`. Entity names are blanked (and `apiKeyName` nulled) only on the ApiKey history, for a reader who did not do it, does not own the key and lacks MasterWorkspace.Read; the other routes return names unchanged.

`targetWorkspace` (header or query, on any authenticated route) is effective only when the active workspace is a master and the target is an active direct sub-workspace; otherwise the whole request is 403 plain text. The permission checked is the caller's in the sub-workspace.

## Event (`EntityAuditEventDto`)

`id, timestamp (UTC, ends Z), entityType, entityId, entityName, operation, zones[] (always an array), result, userId, userDisplayName, authMethod, apiKeyId, apiKeyName, targetUserEmail, correlationId, correlationEventCount (>= 1), entityExists`. Enums travel as names. `targetUserEmail` is null in a history and filled in the workspace log and CSV. An event carries no entity payload: no credential property, row value, process definition or key secret. `apiKeyName` is "Label (KeyName)" or the bare KeyName, copied into the event, so deleting the key leaves old events intact.

- AuditEntityType (14): Process, Schedule, Webhook, FormTemplate, FormApplication, DocumentTemplate, Credential, DataModel, DataStore, CustomAction, Workspace, User, ApiKey, AuditLog.
- AuditOperation (7): Create, Update, Toggle, Delete, Import, Export, Restore. Restore is written by a process-version restore. Names are matched case-insensitively; numbers are refused (1015).
- AuditResult: Created, Overwritten (Import), Activated, Deactivated (Toggle); null otherwise.
- AuditAuthMethod: Token, ApiKey, Mcp (Mcp since v3.5.0, a call through the hosted MCP client).

Zones (which part changed): definition, notifications, "data retention", "custom url", permissions, ownership, security, visibility, publication, assignees, name, certificate, authorization, attributes, columns, rows, secrets, and "Version N" for an event on a process version (it names the version, not the process). A single-field rename of most entities carries an empty `zones[]`.

Correlation: events written by one request share a `correlationId`; `correlationEventCount` is the batch size. Measured: duplicating a process then deleting it wrote separate correlation ids per request, and a version event shares the id of its parent create (count 2).

## What writes events (and what does not)

Writes: process create, save, delete, toggle, duplicate; version save, rename, restore, set-active, delete; schedules; webhooks; custom URLs; form template and application; document template; credential create, save, certificate, OAuth token, delete (never properties); data model; data store schema and CSV row jobs; custom action upload and delete; entity import and export (one event per entity); workspace members, workspaces, mandatory 2FA, API keys.

No event: a toggle to the state the entity already has; a credential test or token refresh; single Data Store row writes (only CSV jobs, zone `rows`); an import with `overrideData=false` over an existing entity (nothing is imported). Import writes `Import` with result Created or Overwritten, never Create or Update, plus an Import event per imported process version. The import endpoint still answers 200 with an empty body when it skips an entity: the audit trail is right, the response contract is the gap.

## CSV export

`dateFrom` and `dateTo` are required; same filters as the log (`entityType`, `operation`, `userId`, `correlationId`, `targetWorkspace`); no paging. UTF-8 with BOM, `text/csv; charset=utf-8` (measured), chunked, `Cache-Control: no-store`, no file name. 13 columns in fixed order: Timestamp, User name, User Id, Auth Method, Api Key (the key name, not its id), Operation, Entity Type, Entity Name, Entity Id, Zones (", " joined), Target User Email, Correlation Id, Result. No `correlationEventCount` or `entityExists`. Any cell starting `= + - @`, a tab, CR or LF gets a leading `'`. An empty period is 200 with the header row only. A successful export writes an `AuditLog`/`Export` event. The row limit is decided before the first byte, so the file is never cut; a failure after the first byte aborts the connection.

`audit-export` writes the file and returns `{exported, path, bytes, rows}`, never the content. The export is built in memory by the client: keep periods short.

## Errors (400, coded list `[{statusCode, value, target}]`)

| Code | Name | When | target |
|---|---|---|---|
| 1014 | AUDIT_LOG_PERSONAL_WORKSPACE | any read in the personal workspace | null |
| 1015 | AUDIT_LOG_INVALID_FILTER | bad enum name, number, non-ISO date, `dateFrom` not before `dateTo`; one entry per bad filter | the parameter (measured: `dateFrom` for an inverted period) |
| 1016 | AUDIT_EXPORT_PERIOD_REQUIRED | export missing a date; one entry per missing date | `dateFrom` / `dateTo` |
| 1017 | AUDIT_EXPORT_PERIOD_TOO_LONG | period over `exportMaxDays` | measured: the limit as text (`"30"`). The released source reads as the config name `ExportMaxPeriodDays`; match on the code, not the target |
| 1018 | AUDIT_EXPORT_TOO_MANY_ROWS | more rows than `exportMaxRows` | `ExportMaxRows` (source; not provoked live) |

Error bodies do not echo the bad filter value. No token is 401; a member without the permission is 403.

## Dates

ISO 8601 only: `2026-03-01`, or a time to the minute, second or 7-digit fraction, with an optional `Z` or offset; no zone means UTC. Local formats are refused (1015). The tool checks the shape before the call. Export periods are measured as elapsed time with a one hour tolerance.

## Config (instance level)

`EntityAuditConfig`: RetentionDays 90 (1..3650), ExportMaxPeriodDays 30 (1..3650), ExportMaxRows 1,000,000 (1..1,000,000). A value out of range stops Web-Api at startup. If the `entity_audit_event` table is missing, audit writes fail quietly but every read and the export fail.

## Mandatory 2FA gate (operational)

The workspace OTP routes (`GET/PUT api/Workspace/{parentId}/otp`) sit behind the same proxy gate as everything else: `workspace.OtpEnabled && !userOtpEnabled` answers 406 on every call scoped to that workspace. Enabling mandatory 2FA while the acting admin has no personal 2FA locks that admin out, including the call that would turn it off; recovery is interactive TOTP enrolment. A `PUT` with the id of the active sub-workspace is 403. Never toggle it in an automated test without a recovery plan.
