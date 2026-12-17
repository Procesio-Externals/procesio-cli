# PROCESIO Data Store - build & use

**Data Store** is PROCESIO's user-defined dynamic-table feature: a tenant defines a
typed table (columns backed by a data model) and reads/writes its rows. It is
API-first, it surfaces as a **Process Designer action**, and it can be triggered from a
**form** - the same operation reachable three ways over one service.

## The model (know this before building)

- A data store = **metadata** (name + typed columns) + **rows**. Rows are JSON objects
  keyed by **column display name**, never the internal alias. Values are arbitrary JSON.
- **Primary-key columns** identify a row for update/delete. Four system columns are
  read-only and managed by the platform (`CREATED_ON`, `UPDATED_ON`, and the created/
  updated user ids).
- Two **permission entities** gate it: `DataStoreSchema` (create/alter/drop the table)
  and `DataStoreRows` (read/write rows + CSV). A user may hold one without the other.

**When to use it.** Reach for a Data Store when a process needs a small, tenant-owned,
queryable table it can also read/write from a form (a lookup list, a queue, a
submissions log). Prefer a **data model** (data type) for the *shape* of a variable, and
an **external DB action** (Execute Query/Command over a DB credential) when the data
already lives in a real database you own.

## Tool actions (`procesio datastore-*`)

Metadata: `datastore-create` / `-update` / `-modify-column` / `-delete` / `-get` /
`-list` / `-list-restricted` / `-from-data-model` / `-from-json` / `-get-data-model`.
Rows: `datastore-get-rows` (paged read with filters/sort), `-add-rows`, `-update-row`,
`-delete-rows`. CSV jobs: `datastore-export-start` / `-export-download` /
`-import-start` / `-import-failures`.

- **Reads: `POST …/rows/filter`** - **pagination on the query string**
  (`?pageNumber=&pageItemCount=`), body a RECURSIVE filter tree + sort:
  `{filter:{id,logic(0/1/2),items:[{id,type(1 condition|2 group),logic,condition:{id,column,
  operator,value,auxValue?}}]}, sort:[{column,direction(1 asc|2 desc)}]}` (no body = read
  all). `datastore-get-rows` builds this from `--filters '[{column,operator,value}]'`
  (+`--logic and|or`) or takes a raw `--filter`/`--body`. Operators are `QueryOperators`
  (0–20); pass a name (`Equals`,`Contains`,`Between`,`In`,`IsNull`,…) or number.
- **Update = `{values:{…}, filter:<tree>}`; delete = `{filter:<tree>}`** - a **non-empty
  filter is mandatory** on both (there is no key-array form). `datastore-update-row`
  takes `--values` + `--filter/--filters`; `datastore-delete-rows` takes `--filter/--filters`.
- Row dicts are keyed by **display name** everywhere (add/update/delete).

## Process Designer - the "Data Store" action

A native **`Data Store`** node runs one operation against a store. Operation is
`DataStoreOperationType` shown as **SELECT / INSERT / UPDATE / DELETE**
(SelectRows=1 / InsertRows=2 / UpdateRows=3 / DeleteRows=4).<!-- hosted:strip --> Its inputs use a dedicated
FE mapper component (`Data_Store_Mapper`) to bind the store id, the operation, and the
Set-Values / Match-Where maps. It is a platform (native) action dispatched by
`IsProcesio`, so there is **no code-visible action GUID** - resolve it by name from the
live action catalog (`procesio list-actions-catalog`) when authoring a flow, and refresh
the tool's bundled catalog from `/api/Actions` after a platform release.<!-- /hosted:strip -->

## Forms - the Data Store trigger

**The rule: a form that needs Data Store rows reads them itself.** Do not build a process
whose job is to read a Data Store for a form. Measured<!-- hosted:strip --> on production<!-- /hosted:strip --> (<!-- hosted:strip -->2026-11-19, <!-- /hosted:strip -->a 200-row store, 50 rows returned, 25 runs each): a saved query answers in a median of 29 ms and a row READ in 33 ms, one call each; the same read through a one-action process takes a median of 266 ms over two calls (publish, then a synchronous launch) and leaves a process instance per click. In the browser the click took about 55-80 ms against 210-290 ms. A real process has more than one action, so the gap only grows. The process audit reports
such a process as `datastore-read-only`.

Two ways, both an element event with the action `RUN_DATA_STORE_OPERATION`:

- **READ** (also ADD/UPDATE/DELETE) - point-and-click on ONE store, with filters.
- **QUERY** - runs one of the form's **saved queries**: MySQL stored on the form template,
  bound to Data Store tables and columns, with `@name` parameters mapped from form fields.
  Use it for joins, several stores, aggregates, sorting, or anything a filter cannot say.
  Build it in the form config (`queries` plus an event `{do: datastore, operation: query,
  query: <name>}`), or on a live form with `form-set-saved-statement` and
  `form-set-element-event --operation QUERY`.<!-- hosted:strip --> Full contract:
  `tools/procesio/PROCESIO-FORM-QUERIES-NOTES.md`.<!-- /hosted:strip -->

**When the form opens.** Put the read on the form's own onLoad (config top-level
`"events": [{"on": "load", "do": "datastore", ...}]`), not on a button and not in a process
called on load: the rows are there when the form appears, with one call per read. A READ
filters with conditions (`{"column": "Category", "op": "equals", "field": "category"}`); a
QUERY takes parameters from fields or typed values.

**Writes.** ADD / UPDATE / DELETE map columns to form values and return only `success`. An
UPDATE needs filters and must not map a key column; a DELETE without filters deletes every row
whose mapped columns all match, so map only the key. To change rows and show the result in
one click, use one saved query with several statements (the write, then the SELECT last). A
failed write shows only a generic toast: map `success` and show your own message.

**Row limits.**<!-- hosted:strip --> The backend does not limit what a form read returns.<!-- /hosted:strip --> Load at most 200 rows
into a table and 100 into a dropdown (`LIMIT` in the query, `countPerPage` on a READ); page or
filter for more.<!-- hosted:strip --> Saved queries need Web-Api v3.3.0 / form-runtime v1.34.0 or later.<!-- /hosted:strip -->

**Dropdowns.** Map `rows` to a select (or radio group) and alias the columns `value` and
`label`; the builder sets the select's `sourceType`, without which the options stay empty.

To show the rows in a table, map `rows` to the table's name: the table must be
`"dynamic": true` and its column keys must equal the returned column names (the store's
display names). The builder writes the dynamic row's source path, which is the only target
that fills the cells. A process's list output reaches a table the same way.

A form element can trigger a Data Store operation the same way it triggers a process
(RUN_PROCESS). The event action is **`RUN_DATA_STORE_OPERATION`**; wire it surgically
with `procesio form-set-element-event --action RUN_DATA_STORE_OPERATION --data-store-id
<id> --operation READ|ADD|UPDATE|DELETE` (or in a full form rebuild via a control event
`do: datastore`). Config shape: `{dataStoreId, operation, inputMap, outputMap, filters?,
areFiltersConfigured?}`. **Filters apply to every operation except ADD.** <!-- hosted:strip -->The form
runtime calls the anonymous `api/Form/dataStore/{id}/rows(/filter)` endpoints with the
form context in headers - the form does not need the tenant's DataStore permissions.<!-- /hosted:strip --><!-- hosted:add A Data Store event runs for anyone who can open the form, so treat every store a public form reads or writes as public. -->

## Verify (never call it done on compile)

Round-trip a store end to end: create (from-json is quickest), add rows, read them back
with a filter, update one by its PK, delete it - asserting `affectedRows` each step and
that the filtered read returns exactly the rows you expect. Then build a process with a
Data Store SELECT node and run it, and (if a form is in scope) render the form and fire
the trigger. See the build-and-test playbook, forms section.

## Row deletes and bulk imports over REST (measured 2026-11-29)

- A delete's filter tree takes `In` on a Guid key column with the ids as text. A composite key is an OR of AND groups (`logic` 2 = OR, 1 = AND; a group item has `type` 2 and its conditions under `group`): `{"logic": 2, "items": [{"type": 2, "group": {"logic": 1, "items": [<one condition per key column>]}}, ...]}`. Equality on a DateTime key column takes `YYYY-MM-DDTHH:MM:SS`.<!-- hosted:strip -->
- Bulk import: an in-process Web API client on a warm HTTPS connection imported about 10,000 rows, 1,000 of them carrying image data URIs (about 33 MB in all), in about 15 s, in batches of at most 3 MB. The CLI costs about 3 s of start-up per call, so run a large import from one process rather than one CLI call per batch.<!-- /hosted:strip -->
