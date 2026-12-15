# Process versions: which definition a read, an edit and a run use

A process can have saved versions, and one of them can be active (Web-Api v3.4.0, on production
since 2026-12-10). Measured on production 2026-12-15 unless a line says otherwise.

## The one rule

**An editor works on the draft. A caller starts the active version.**

| Who | Definition |
|---|---|
| the designer, every in-place edit, validation, lint, audit, picture | the draft |
| a form, a webhook, a schedule, a parent process, a plain run | the active version, or the draft while none is active |

Once a version is active, the process does not go back to running the draft. Activating another
version is the way to change what callers run.

## What the platform does, and the trap in it

- `GET /api/Projects/{id}` answers the **active** version. `?draft=true` answers the draft.
- `PUT /api/Projects` always writes the **draft**.
- ⚠ So a plain read followed by a save replaces the draft with the active version plus one change,
  and answers success. The draft's other changes are gone.
- A definition read from a version carries `versionId`, `versionNumber`, `versionName`. The draft
  has them null. Both carry `activeVersionId`, `activeVersionNumber`, `activeVersionName`.
- `?variablesOnly=true` answers the `activeVersion*` fields and no `versionId`.

## How the tool handles it

- Processes are read in one module, `processread.py`, through two functions: `read_draft` for an
  editor and `read_as_caller` for what a form or a parent process maps to. A test fails when any
  other module reads a process by hand.
- The client refuses a save whose body has a `versionId`, so a version cannot be written over the
  draft by accident, not even with `put-projects`.
- `get-process` answers the draft. `--version active`, `--version 3` or `--version "name"` read
  another one. With an active version the answer carries `versions`: which one is shown and which
  one callers run. `read-flow-graph`, `process-digest` and the like take `--version` too.
- `run-process` runs what callers run and names the version that ran. ⚠ After an edit on a process
  with an active version, check the edit with `run-process --version draft`. Without it the old
  version runs, and the check proves nothing.
- An edit's result carries `versions.next` when a version is active: the change is in the draft and
  nobody runs it yet.
- A form map is resolved against the active version's variables. A variable that exists only in the
  draft cannot be mapped until its version is active.

## Putting an edit in use

1. Edit. 2. `run-process --version draft`. 3. `process-version-save --name "..."`.
4. Ask the owner. 5. `process-version-activate --version <number>`.

To take it back: `process-version-activate` with the previous number, which step 5 answers under
`previous`.

## The routes

All under `/api/Projects/{id}/versions`:

| Action | Route | Notes |
|---|---|---|
| `process-version-list` | `GET` | newest first; `isActive` |
| `process-version-save` | `POST {name, description}` | copies the saved draft; the draft must be valid |
| `process-version-activate` | `POST /{versionId}/set-active` | changes what callers run |
| `process-version-rename` | `PATCH /{versionId}` | name and description |
| `process-version-restore` | `POST /{versionId}/restore` | writes the version over the draft; empty body |
| `process-version-delete` | `DELETE /{versionId}` | 400 code 473 on the active one |

- 20 versions per process, 50 characters per name (code 146). Two versions may share a name, so the
  tool asks for the number when a name is not unique.
- `process-version-restore` refuses while the draft holds changes that no saved version has.
- Running a chosen one: `POST /api/Projects/{id}/instances/publish/{versionId}`, where the process
  id itself stands for the draft, then `POST /api/Projects/instances/{instanceId}/launch`. A
  version that does not exist answers 400 code 373.
- An instance keeps the number and the name of the version it ran (`versionNumber`,
  `versionName`), null when it ran the draft.
- `POST /api/Projects/{id}/duplicate?versionId=` copies that version (`duplicate-process
  --version`). Without it the draft is copied.
- An export file holds the draft and the active version. `export --process-versions all` puts in
  every saved version. An import keeps them and never activates one (read in source).
- Deleting a process deletes its versions (read in source).

## Older installations

`?draft=true` is ignored where the feature does not exist, so reads and edits work as before. The
version actions answer that the installation has no process versions (the 404 is the expected
answer of an older Web-Api; not measured against one).
