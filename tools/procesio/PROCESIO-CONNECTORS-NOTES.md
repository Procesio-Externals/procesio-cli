# PROCESIO connectors & platform actions - what the tool resolves live vs what it bundles

Scope: how PROCESIO's built-in **connectors** and **platform actions** reach this tool,
and the specific ones added in the Aug-Sep 2026 wave and in v3.0.0 (2026-10). Companion to
`PROCESIO-CUSTOM-ACTION-NOTES.md` (which is about *building* NuGet custom actions) and
`PROCESIO-SQL-ACTIONS-NOTES.md`.

## The one rule that governs "is a new action supported?"

The process builder resolves the **action catalog live** at build time
(`dto/process/builder.py` `prepare_ctx` → `GET /api/Actions?getFullAction=true` on the
target workspace) and only falls back to the bundled `dto/data/action_catalog.json`
when the live fetch is slow or fails. Credential types are likewise live-resolved
(`GET /api/Credentials/types`). **Consequence:** a new platform action or a new
credential type works at runtime the moment PROCESIO ships it - no tool change. What
goes stale is the *offline* bundle (the fallback) and the human notes.

Refresh the offline bundle with `dto/data/_refresh.py`:

```
python tools/procesio/dto/data/_refresh.py --profile <name> --workspace-id <guid> --procesio-only            # report
python tools/procesio/dto/data/_refresh.py --profile <name> --workspace-id <guid> --procesio-only --write    # apply
```

Always pass **`--procesio-only`** when the refresh runs against a real workspace: it
keeps only `isProcesioAction=true` entries, so that workspace's own uploaded custom
actions never leak into the platform bundle. It is additive by default;
`--replace-existing` also updates the shape of actions already bundled (diff before
committing - an in-place shape change silently alters every process the builder emits).

## Three action kinds (do not conflate)

`RunActionDto.ActionType` has three values:

- **Platform (built-in) action** - seeded in the DB, `isProcesioAction=true`, global to
  every workspace. Uploaded by admins via `POST /api/PlatformAction`. This is what the
  catalog bundle mirrors. Connectors like Prelude/Redis/Data Store are platform actions.
- **Custom action** - a developer's NuGet package implementing `IAction`, uploaded per
  workspace via `POST /api/Actions` (multipart), `isProcesioAction=false`, run by the
  Action-Execution service. Namespace blacklist on upload (Reflection, Diagnostics.Process,
  IO, InteropServices, Loader, …).
- **Connector action** - the *design-time* execution of a connector's property/event to
  populate dynamic UI (chained dropdowns, previews): `POST /api/Actions/event`
  (`ConnectorActionRequestDto`), async, results over SignalR (`ConnectionId`) or polled
  at `GET /api/Actions/event/{id}`. A built-in connector (e.g. Data Store) exposes
  `OnReady`/`OnChange` handlers with `OutputTarget.Options` to fill selects.

## New/relevant `FeComponentType` values (custom-action / connector control types)

Backend enum `Action-Core/.../Utils/FeComponentType.cs`; serialized lowercase-hyphenated
(e.g. `Data_Store_Decisional` → `data-store-decisional`). Do not confuse with the FE
form-element enum `ElementType`.

- `Ai_Decisional_Case = 44`, `Credentials_Ai = 45`
- `Data_Store_Mapper = 46`, `Data_Store_Decisional = 47`
- `Auto = 102` (Action-Core 2.x, v3.0.0); also new: `FeTextFormat.DATASTORE = 8`
- (also in play: `Map_Parameters = 43`, `Credentials_Db = 32`, `Document_Mapper = 38`,
  `Document_Select = 39`, `Form_Template = 42`)

## The connectors/actions added in the Aug-Sep 2026 wave (all prod-verified)

- **Prelude** connector (`isProcesioAction=true`) - phone verification + lookup via
  prelude.so. Credential is a **REST_API/Bearer** derived template ("REST API/ Prelude",
  base `https://platform.prelude.so`); pick the operation via a `SelectedAction`/
  `Operation` select. Inputs vary by operation (Target, TargetType, Code, Method,
  PreferredChannel, SenderId, TemplateId, Variables, Locale, CodeSize, ForceChallenge,
  CallbackUrl, CorrelationId, IncludeCallerName); output `Result`/`Status`/
  `VerificationId`/`RequestId`. Confirms the old "Prelude" worked-example in
  `PROCESIO-API-NOTES.md` is now a **real shipped connector**, not just an illustration.
  - **Email targets too** (seen in the designer, 2026-10): `Target Type` offers Phone number and
    Email address (empty = detect: a value with `@` is an email). On Prelude's side, email codes
    (`target.type: email_address` on `POST /v2/verification` and `/v2/verification/check`) must be
    switched on for the account by Prelude support. The action's description still says "phone
    verification codes" only.
  - The panel can be set up with no credential: the Operation select lists Send verification code /
    Check verification code / Look up phone number from the catalog, and the Input and Output tabs
    follow the operation. Without a credential the process cannot be saved valid, so a film or demo
    that has no Prelude key shows the setup and does not run it.
  - The credential field's tooltip names `https://api.prelude.dev` (Prelude's real v2 API host),
    while the derived credential template's base URL is `https://platform.prelude.so`: check which
    one a saved credential ends up calling before trusting either.
- **Redis** connector + Redis credential - code merged (Web-Api #1452 validation +
  test client, Process-Execution #250), but **NOT yet activated on PROD**: as of
  2026-09-21 `Redis` is still absent from `GET /api/Credentials/types` (35 types, no
  Redis), so a Redis credential cannot be created there yet. Contract is documented in
  `dto/credential/description.md`; treat as shipped-not-activated until it appears live.
  Still NOT activated at the v3.0.0 release (2026-10-21): `Redis` is absent from
  `GET /api/Credentials/types`.
- **Query Store** action (`DataStoreQueryAction`) - query a data store from a process.
  Input `Query` in a **code-editor whose text format is `datastore`** (the new format,
  alongside `sql`/`python`/`ruby`), plus `Parameters` (map-parameters) and `Timeout`
  (60-1800); output `ResultRows` (datatype) + `TotalCount`. This is the read path a
  process uses; the interactive rows API is the `DataStore` REST surface the tool
  already maps. Since v3.0.0 (2026-10) `Query` is a `;`-separated script: no transaction, at
  most one row-returning statement (error 2003 otherwise, raised after the script ran), user
  variables allowed, a misspelled `@param` reads as NULL silently. Full contract in
  `PROCESIO-QUERY-STORE-NOTES.md`.
- **CURL** action (`CurlAction`) - `CurlCommand` (code-editor) in → `Result` (datatype),
  `Status` (number), `Error`. "Run curl commands."
- **Data Store** connector in the process designer - operations
  `SelectAll/SelectWhere/InsertRows/UpdateRows/DeleteRows` (sent by NAME), a WHERE tree
  using the 21-value `QueryOperators` vocabulary (superset of the REST filter operators;
  the tool already carries 0-20 in `handlers/datastore_ops.py`), and the
  `Data_Store_Mapper`/`Data_Store_Decisional` control types above. In the FORM designer,
  a data store is not an element - it is an event action
  `RUN_DATA_STORE_OPERATION` (config `{dataStoreId, operation READ|ADD|UPDATE|DELETE,
  inputMap[], outputMap[]}`) attachable to any element's `field-events`.

## The connectors/actions added in v3.0.0 (2026-10, prod-verified)

- **GUID Converter** (Utilitary, listed after Generate GUID), actionId
  `77f61c6d-0000-0200-0000-00000000b001`. Input `Input` (required) plus `InputFormat`, a select
  of AutoDetect / Standard / Hex / HexBigEndian / Number / Base64 / Base64DotNet. Outputs
  Standard, Guid, Hex, HexBigEndian, Number, Base64, Base64DotNet. It converts between the
  standard text form, the `0x` hex literal PROCESIO stores for a Data Store Guid column
  (`BINARY(16)`, the `Hex` output), a decimal number and Base64, in both byte orders.
  AutoDetect refuses ambiguous input (codes 1009-1012), so name the format when it is known.
  See the Guid sections of `PROCESIO-QUERY-STORE-NOTES.md` for why the byte order matters.
- **Azure Storage** connector, id `83838383-0000-0000-0000-aaaaaaaaaaaa`. Inputs Credentials,
  Resource (Blob / Container), Operation (14 operations, e.g. Upload blob, List blobs by
  prefix, Copy blob, Create container), Container, BlobName, InputFile, Prefix, BlobNames,
  DestinationContainer, DestinationBlobName; outputs Result, UploadedBlobName, OutputFile,
  Names, Details.
- **"Azure Storage Account" credential**, a new ROOT credential type `AZURE_STORAGE` (= 10),
  live in `GET /api/Credentials/types`. Fields (`be_id`): `AuthenticationType` (radio; the
  option values are GUIDs, their `be_value`s are `SharedKey` / `ServicePrincipal`),
  `AccountName`, `AccountKey`, `TenantId`, `ClientId`, `ClientSecret`, `BlobEndpoint`. It is
  NOT the older derived template "OAuth2 (REST API) / Azure Storage"
  (`REST_API_OAUTH_PREDEFINED`). Contract in `dto/credential/description.md`.
- **Call Subprocess** gained two engine-written OUTPUT settings: "Call subprocess child
  instance id" (`...a03fe3`) and "Call subprocess child instance id list" (`...a03fe4`). They
  fill `Auto` (type 50) variables on the INSTANCE, named `{ActionName}_{PropertyName}` (e.g.
  `Call_Subprocess_ChildInstanceId`). **Fixed in prod 2026-10-22:** both settings now come
  back as type `auto` and their instance variables as `Auto` (type 50). The earlier state is
  gone (2026-10-21 the settings were still served `ignore` and the variables typed 20, which
  is why the old advice was to read them by name - no longer needed). The started-flow slot
  (`...a03fe2`) stays type `ignore`; the builder treats `ignore` and `auto` alike and finds it
  by id, so the fix needs no builder change (`_HIDDEN_SETTING_TYPES` already covers both). The
  offline bundle (`dto/data/action_catalog.json`) was corrected to type the two slots `auto` to
  match. Auto variables are engine-owned: read-only, always returned on instance / history /
  archive reads, and kept through data-retention cleanup. The child instance ids are also kept
  after the parent resumes.
- **Query Store** became multi-statement (see its entry above).

The offline bundle was refreshed for this wave on 2026-10-21 (238 actions: GUID Converter and
Azure Storage added, Call Subprocess and Query Store replaced).

## Scripting languages

Python, Javascript, Node, **Ruby**, and **CURL** - no C# scripting action (C# is the
custom-action NuGet path). Each takes a `Code` string and returns an output. Node, Python
and Ruby share one shape: `Timeout` (10-180 s, default 60), `Single Result`, `List Result`,
`Stdout` and `Error`; Javascript has only `Output` (no Timeout, no Error). See
`PROCESIO-NODE-MODULE-WHITELIST.md` / `PROCESIO-PYTHON-ACTION-NOTES.md` for the sandbox, and
the live-behaviour section of the latter for how the four compare when run.

## v3.1.0 (2026-11-02): OAuth2 authorization and custom actions with Azure Storage

- Authorizing an OAuth2 credential (`GET api/Credentials/authorize/{id}`, then the provider's
  callback) now binds the `state` to the user who started it, for 10 minutes and one use. The
  callback needs that same user's PROCESIO session in the browser: start and finish the
  authorization in one signed-in browser. Failures redirect to the app with an `?error=` message.
- A custom action (.nupkg) that declares an `AZURE_STORAGE` credential receives null, with no error
  and no log line: Action-Execution has no builder for that credential type. The built-in Azure
  Storage connector works. Use a REST or custom credential in a custom action instead.

## The credential types prod offers (read 2026-11-15)

`get-credentials-types` on Main-PROD lists 36. `credential-create` handles any of them: it reads
the chosen template live (`prepare_ctx`) and maps `properties: {label: value}` onto it, so a new
type needs no tool change. The list, for reference (it moves; read it live before relying on it):

- **General:** REST API, REST API / Prelude, SQL (SQL Server or MySQL by Server Type), SFTP,
  Outbound e-mail (SMTP), Inbound e-mail (POP3 or IMAP), Azure Storage Account, HashMac Key,
  AI OpenAI Compatible.
- **OAuth2 (REST API) / ...**, each a REST template with the provider's base URL pinned: Azure
  Storage, GitHub, Google Analytics Admin, Google Analytics Data, Google Calendar, Google Chat,
  Google Docs, Google Drive, Google Forms, Google Mail, Google Meet, Google Sheets, Google Slides,
  Google Tasks, Microsoft Bookings, Microsoft Graph, Microsoft Tasks, Microsoft Teams, OneNote,
  Outlook Calendar, Outlook Contacts, Outlook Mail, People, Sharepoint, YouTube Analytics, YouTube
  Data, YouTube Reporting.

**Creating one over the API fails** (measured 2026-11-22 on "OAuth2 (REST API) / Google Drive"):
POST /api/Credentials answers HTTP 400 for the predefined OAuth2 templates, so the credential's
owner creates it in the PROCESIO UI and signs in with the provider there.

An OAuth2 credential saved over the API is not usable until it is authorized: the provider's
consent runs in a signed-in browser (previous section), which the tool cannot do for you.

**Upload Bulk** (an SFTP action, new to the bundled catalog on 2026-11-15): uploads a list of
Files to an SFTP credential's server. Inputs: Select FTP Server (SFTP credential), Files (list
of File), Target Folder (empty = root), SFTP Connections (parallel connections, 1 to 20, default
1). Output: Errors, one entry per file that could not be uploaded, so an empty list is the
success test.
