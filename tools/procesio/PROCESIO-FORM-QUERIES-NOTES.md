# PROCESIO form queries - saved Data Store SQL on a form template

A form template can carry its own **saved Data Store queries**: SQL statements stored on the
template, bound to Data Store tables and columns, taking named parameters. An element event
runs one by id. The browser never sends SQL: the runtime sends the query id and the parameter
values, and the server runs the stored text. Data Stores are MySQL-backed, so the dialect is
MySQL (the statement rules are those of the Query Store action, `PROCESIO-QUERY-STORE-NOTES.md`).

Verified against a live environment, 2026-11.

## Use it instead of a process for reads

When a form only needs Data Store rows, a saved query (or a READ event) is the way, not a
process with a Data Store or Query Store action. Measured on production (2026-11-19, a 200-row store, 50 rows returned, 25 runs each): a saved query answers in a median of 29 ms and a row READ in 33 ms, one call each; the same read through a one-action process takes a median of 266 ms over two calls (publish, then a synchronous launch) and leaves a process instance per click. In the browser the click took about 55-80 ms against 210-290 ms. A real process has more than one action, so the gap only grows. Verified end to end on
production the same day: saved through `form-create`, kept by the server, run anonymously
on a public form, and a click in the browser filled a dynamic table.

**Versions, final shape, row limits** (from the form-runtime team, 2026-11-19). The shape is
final: `queryId` on the event, the queries on the form template. Saved queries need **Web-Api
v3.3.0, form-runtime v1.34.0 and user-playground v1.117.0** (`procesio server-build` reads an
installation's Web-Api version). The backend does not limit the rows a form read returns:
keep **200 rows for a table or dynamic row and 100 for a dropdown, select or radio group**
(`LIMIT` in a query, `countPerPage` on a READ). The builder warns when a query with no LIMIT,
or a READ above those numbers, fills one of them. `sourceType` is mandatory for options built
from rows: `JSON` (verified) or `static-list` both read a list of `{label, value}` objects.

**Older builds do not have it.** Production has had it since at least 2026-11-19. Check
before relying on it elsewhere: on a build without saved form queries, `GET api/FormTemplate/{id}` has no `queries` key at all, there is no
`api/Form/dataStore/query/{id}` route, and a save that carries `Queries` answers 200 and stores
none. The form and its QUERY events are kept, pointing at a query that does not exist.
`form-create` and `form-edit` compare the read-back with what they sent and warn ("did not
keep its saved queries"); `form-set-saved-statement` fails with `not_persisted`. (Seen on
Main-PROD on 2026-11-15; the feature was built and checked against DEV.)

Three different things, do not confuse them:

- **Data Store event, READ/ADD/UPDATE/DELETE** - point-and-click row operations on ONE store
  from a form event (`FORM-DEV-GUIDE/06-PROCESS-INTEGRATION.md`, "Data store from a form").
- **Form query** (this note) - the same event with operation `QUERY`: stored SQL over one or
  more stores, with parameters.
- **Query Store action** - SQL from a PROCESS step, not from a form.

## On load, in a dropdown, and what the designer saves

Built in the designer and run in the form runtime on production (2026-11-19):

- **A form loads its data with no click.** The form's own triggers (Form settings > Events:
  onLoad, onBeforeSubmit, onAfterSubmit) take a Data store operation like any element. They
  are saved in `Data.events` as `{id, type, action, config}`, `type` = `FORM_LOAD` /
  `FORM_BEFORE_SUBMIT` / `FORM_AFTER_SUBMIT`, with the same `RUN_DATA_STORE_OPERATION` config
  an element event has. Several onLoad events all run when the form opens (a READ and a QUERY
  together: two calls, about 60-110 ms each). In a config: top-level `"events": [{"on": "load",
  "do": "datastore", ...}]`.
- **A dropdown takes rows too.** `rows` mapped to a select's `sourceValue` fills its options,
  but only if the select has a `sourceType` (`JSON`): with none, the runtime builds no option
  and the dropdown says "No data available", with no error. **The designer does not set it**
  when you map rows to the select, so a form built only in the designer gets an empty
  dropdown. Each row becomes `{name: row.label or row.name, value: row.value}`, so alias the
  columns: `SELECT Sku AS value, Product AS label ...` (an alias that matches no column keeps
  its own spelling). The builder sets `sourceType` when `rows` names a select or radio group.
- **A parameter can take a typed value**, not only a form field: the designer stores it as
  plain text on the right (`{"left": "@minqty", "right": "50"}`). In a config:
  `{"left": "@minqty", "value": "50"}`.
- **"Execute query" makes a new query per event**, named "Query N" until renamed: the
  designer has no list of the form's existing queries to pick from. A table or a column goes
  into the SQL as a chip, inserted with Ctrl+I or the Insert key in the query editor (typing a
  table name gives plain text, which the save accepts and the run cannot resolve).
- **Save in the designer makes the form a draft, and a draft is offline.** Save sends the
  whole template with `status: 0`; the public link then answers "Form not found" and the
  anonymous read `GET api/FormTemplate/{workspaceId}/{id}` 400, code 501 "User is not
  authorized for the requested action.", for a public form. Publish is the same PUT with
  `status: 1`. `form-create` and `form-edit` publish unless the config says
  `"publish": false`; the surgical writers keep the status they read, and every form action's
  `warnings` say when the form is a draft.
- **A designer tab open while the API writes keeps its old copy.** Navigating to the same
  designer URL does not reload it; its next Save sends the old template and drops what the
  API wrote, with no conflict. Reload the page before saving in the designer.

## Add, Update, Delete (built in the designer, run in the form runtime on production, 2026-11-19)

A row operation maps **a column (left) to a form value or a typed value (right)**, and its only
output is `success`. The designer saves:

```json
{ "dataStoreId": "<store>", "operation": "ADD",
  "inputMap":  [ { "id": 0, "left": "Sku", "right": "<form value path>" },
                 { "id": 1, "left": "Category", "right": "test" } ],
  "outputMap": [ { "id": 0, "left": "success", "right": "<form value path or empty>" } ],
  "filters": [], "queryId": null, "areFiltersConfigured": true }
```

`left` is the column's display name; the designer lists only the store's own columns, never
the system ones. A typed value on the right is stored as text and written as that value (a
number column gets a number). Each operation is one call of about 80-200 ms.

**A form value and a typed value share the right side, and only its shape tells them apart.**
The form runtime reads as a form value a chain of ids that starts at a form variable: the
form's data model root, then the fields container, the element and its value config (four
ids), or the root and attribute ids of the instance tree. Every other text is sent as written
(form-runtime `getFormVariablesAttributeValue`; it reads each id chain inside a longer text
too). This holds for a row operation's inputs, a query's parameters and a filter's right side.
So nothing reports a path that is nearly right:

- a field NAME on the right is sent as that word;
- a path built from the form's id and the words `fields` and `value` is sent as that text
  (seen in the request body), and a number column then answers `400`, code 502, "Data Store row value for column '<column>'
  (Integer): value '<the path>' is not a valid Integer", which names the value and not the map.

`form-set-element-event` resolves the right side before it writes: a field name, an element
id, `Element.config`, `@variable` and a data-model name path (`instance.currentUser.id`) become
the id path, and a path is checked against the live form and refused with the correct one.
`form-create` and `form-edit` resolve a field name and a data-model name path (also a filter's
`field`); any other text stays a typed value. An input that names nothing on the form stays a
typed value and is listed in the answer's `typed_values`; a number is not listed. In
`Element.config` the element is found by its id, then its name, then its DOM id (the `id`
config). A DOM id counts only when the word after the dot is one of that element's configs,
because a new element starts with its type's word as its DOM id: on a form with one image,
`image.png` is a typed value and `image.src` is the config. A DOM id that several elements
carry is refused, with their names. A spelling
that differs from a field's name only in letter case is refused. To send a text that equals a
field's name, give `value` in place of `right`. An output's right side is always a place on
the form, and `rows` takes a table's name (see "Showing the rows in a table" below). A filter's
right side is only checked, never resolved from a name: a filter value may equal a field's name.

| Operation | What it does | Rules |
|---|---|---|
| **ADD** | writes ONE new row from the mapped columns | takes no filters. It fills `CreatedOn`, `UpdatedOn`, `CreatedById` and `UpdatedById` itself (with the form owner when the form is public): unlike a saved query, it needs no audit columns mapped. A key that already exists gives `success: false`. |
| **UPDATE** | sets the mapped columns on the rows the filters match | **needs filters.** With none, the runtime targets the rows whose every mapped column already equals the new value, so nothing changes; and a mapped primary key column is refused by the server: `400`, code 502, "Primary key columns cannot be updated from this endpoint: <column>". Filter on the key, map only the columns that change. `UpdatedOn` / `UpdatedById` move. |
| **DELETE** | deletes the rows the filters match | with no filter it deletes the rows whose every mapped column equals the mapped value: map only the key column(s), or one non-key column deletes every row that shares its value. |

A failed operation shows the runtime's generic toast ("Something went wrong! The data store
operation couldn't be completed. Check your configuration and try again."), whatever the
cause. Map `success` to a field and show your own message from it.

In a config: `{"on": "click", "do": "datastore", "operation": "add", "dataStoreId": "<id>",
"inputs": [{"left": "Sku", "right": "<field>"}, {"left": "Category", "value": "test"}],
"outputs": [{"left": "success", "right": "<field>"}]}`; `update` and `delete` take `filters`
like a READ. `form-create` / `form-edit` read the columns of every store the form writes and
refuse an unknown column, an UPDATE with no filter or of a key column, and warn about a DELETE
with no filter that maps a non-key column.

## A saved query with several statements

Statements separated by `;` run in order as one call (about 100 ms), with no transaction. The
form's `rows` / `count` come from the one statement that returns rows; put it last. Verified:
`UPDATE ... SET Qty = Qty + 1 WHERE Sku = @sku; SELECT ... WHERE Sku = @sku` updated the row
and showed it in a table with `count` = 1 (the rows returned, not the rows changed). A script
whose statements all write returns the affected-row count instead.

- **SQL writes do not maintain `UpdatedOn` / `UpdatedById`** (the row operations do). Set them
  in the statement if the form relies on them.
- Two row-returning statements are refused after the script ran (its writes are kept), and the
  timeout bounds each row-returning statement, not the script (see "What surprises" below).
- Use one for "change, then show the result" in a single click, instead of a write event and
  a read event.

## The saved query

`GET api/FormTemplate/{id}` (designer route, authenticated, `workspaceId` header) returns a
top-level `queries` list:

```json
{ "id": "<guid chosen by the client, stable across saves>",
  "name": "Find product",
  "value": "SELECT Product, Qty FROM  <%1%>\nWHERE Product = @product",
  "variable": [
    { "id": 1, "type": "dataStoreTable",  "variableId": null, "dataStoreId": "<store guid>", "attribute": null },
    { "id": 2, "type": "dataStoreColumn", "variableId": null, "dataStoreId": "<store guid>",
      "columnId": "<column guid>", "attribute": null } ],
  "parameters": ["@product"],
  "timeoutSeconds": null }
```

- **`value`** is the statement. A `<%N%>` tag stands for a Data Store table or column.
- **`variable`** holds one binding per tag, `id` = the tag number. `type` is `dataStoreTable` /
  `dataStoreColumn` (what the designer writes) or the numbers `1` / `2`. A process-variable
  binding is refused: a form query binds only tables and columns.
- **`parameters`** are the `@name`s the statement takes, stored as written (with or without the
  `@`). After the optional `@`: `[A-Za-z_][A-Za-z0-9_]*`, at most 64 characters, not declared twice in the same spelling.
- **`timeoutSeconds`**: `null` means the default of 60; allowed 1..600.
- **Vocabulary**: a *tag* is the `<%N%>` marker in the SQL, a *binding* is the `variable` entry
  behind it, a *parameter* is an `@name`. They are three different things.

### What each route returns

| Route | Queries |
|---|---|
| `GET api/FormTemplate/{id}` (designer) | the full shape above |
| `GET api/FormTemplate/{workspaceId}/{id}` (anonymous render) | `id, name, parameters, timeoutSeconds` only - never the SQL or the bindings |
| the paged form list | `queries` empty |

So an empty `queries` on a list row says nothing; read the template itself.

## Saving: a save without `Queries` deletes them, and the SQL is not checked

`POST` / `PUT api/FormTemplate` take the list as top-level **`Queries`** (PascalCase, like the
other top-level keys).

- ⚠ **The PUT replaces the whole template: a body without `Queries` deletes them.** Every save
  must carry the list. The surgical form actions echo it from the GET; `form-edit` keeps the
  live queries when its config does not mention `queries`, and replaces them when it does
  (`"queries": []` removes all).
- The save validates and answers **400 with one item per problem**, `target` =
  `queries[i] '<name>': <problem>`: a tag with no binding, a tag bound twice, an unknown binding
  kind, a process-variable binding, a Data Store that is not in the workspace, an unknown column,
  stores from different databases, a bad or duplicate parameter name, a timeout out of range,
  empty text, a missing or duplicate id or name.
- ⚠ **The SQL itself is not checked at save.** A syntax error, a wrong column or a statement the
  Data-Store service refuses surfaces only when the query runs. Run it once after saving.
- **A statement written for SQL Server is the usual way to get there.** MySQL refuses it, and
  the run answers without the place: 400 "The query contains invalid SQL syntax." for a syntax
  error, and one of the service's general sentences for an unknown function. `form-create`,
  `form-edit`, `form-set-saved-statement` and `form-get-queries` therefore warn about the SQL
  Server spellings MySQL refuses, each with its MySQL form: `SELECT TOP n`, `[bracketed]` names,
  `OFFSET .. ROWS FETCH NEXT`, `WITH (NOLOCK)`, `OUTPUT INSERTED`, the `dbo.` prefix, `NEWID()`,
  `GETDATE()` and its siblings, `ISNULL(a, b)`, `LEN()`, `IIF()`, `DATEADD()`, a three-argument
  `DATEDIFF`, `TRY_CAST` / `TRY_CONVERT`, `CONVERT(type, value)` and a `CAST` to `INT`,
  `VARCHAR` or another SQL Server type. The list lives in `dto/form/queries.py`
  (`dialect_warnings`). It is a list of known spellings, not a parser: a clean result does not
  mean the statement runs.
- The tool checks the local half before sending (tags against bindings, parameter names, timeout,
  duplicate ids and names) and reports it in the same `queries[i] '<name>': ...` form. Workspace
  facts (does the store exist, is the column on it, same database) are the server's to check.

### A designer save drops a query no event runs

⚠ The designer sends only the queries that some event references by `queryId`. A query that no
event references is **dropped by the next designer save** of that form, silently. So a query
written through the API must be wired to an element event if the form will ever be opened in the
designer. `form-get-queries`, `form-create`, `form-edit` and `form-set-saved-statement` report
such a query under `warnings`.

## The event that runs a query

It is the existing Data Store event with a new operation. Exactly as a designer save writes it
(a button's `onClickEvents` config value):

```json
{ "debounce": 0, "events": [ {
    "id": "<guid>", "type": "CLICK", "action": "RUN_DATA_STORE_OPERATION",
    "config": {
      "dataStoreId": null, "operation": "QUERY",
      "inputMap":  [ { "id": 0, "left": "@product", "right": "<form value path>" } ],
      "outputMap": [ { "id": 0, "left": "rows",    "right": "<form value path>" },
                     { "id": 1, "left": "columns", "right": "" },
                     { "id": 2, "left": "count",   "right": "<form value path>" },
                     { "id": 3, "left": "success", "right": "" } ],
      "filters": [], "queryId": "<query guid>" } } ] }
```

- `dataStoreId` is `null` and `filters` is empty: the stores come from the query's bindings.
- `inputMap.left` is the **declared parameter name**, spelled exactly as in `parameters`;
  `right` is the form value path (dotted guids).
- `outputMap.left` is one of `rows | columns | count | success`. The designer writes all four
  rows and leaves `right` empty for the ones that are not mapped.
- In a `form-create` / `form-edit` config: `{"on": "click", "do": "datastore", "operation":
  "query", "query": "<name or id>", "inputs": [{"left": "@product", "right": "<field name>"}],
  "outputs": [{"left": "rows", "right": "<field name>"}]}`. The builder resolves the query name
  to its id and field names to value paths, and fails on an unknown query, an undeclared
  parameter or an unknown output. On a live form, `form-set-element-event --action
  RUN_DATA_STORE_OPERATION --operation QUERY` does the same for one element: the query name,
  the parameter names and the form side of each row (see "A form value and a typed value share
  the right side" above). It refuses `rows` mapped to a table's or a row's `value` and names
  the row's source path.
- **Showing the rows in a table** takes two things, both verified in the form runtime:
  - `rows` is mapped to the **source value of the table's dynamic row** (the row element's
    `sourceValue`), not to the table's `value` and not to the row's `value`. Either of the other
    two adds one table row per result row with every cell empty, and no error, while `count` is
    still right, so the form looks half-working.
  - each table column's `key` equals the key the row carries, which is the Data Store column's
    display name (`Product`, not `product`). The cell controls' names and ids play no part.
  In a config, name the table (or its row) as the `rows` target and the builder writes the row's
  source path: `"outputs": [{"left": "rows", "right": "<table name>"}]`, with the table declared
  `"dynamic": true` and its columns keyed by the returned names. The mapping survives a designer
  save. A write followed by the list query on the same trigger refreshes the table: the events
  of one trigger run in order.
  - A process's list output (`RUN_PROCESS`) fills a dynamic table the same way, through the
    row's source; the builder resolves a table name there too (verified in the form runtime).
  - A `rows` target that names a **static** table (or its row) is refused at build: a static row
    has no source to fill, so the save would succeed and the table would stay empty. A dynamic
    table nested in a section, column or tab is wired the same as a top-level one.
  - Every dynamic row the builder writes now declares `sourceValue` in its data model, whether a
    query fills it or not, because the designer's own capture has it on every dynamic row. The
    next `form-edit` of an older form built by the tool therefore adds that one attribute to each
    dynamic row; nothing else on the table changes.

## An INSERT has to bring its own user id

A Data Store row carries `CreatedById` and `UpdatedById`, both required and without a default.
The Data Store row operations of a form fill them; a saved query does not. There is no
server-supplied parameter for the caller either, so the statement names both columns and the
form supplies the value:

- **The statement:** `INSERT INTO <%1%> (<%2%>, ..., CreatedById, UpdatedById) VALUES (@a, ...,
  @who, @who)`. Without the two columns the run answers 400 "The required column 'CreatedById'
  has no default value and was not supplied." The save accepts it: the statement is not read
  until it runs.
- **The value is a plain parameter.** A Guid-shaped string is bound as a Guid before the
  statement runs, so `@who` works and `UUID_TO_BIN(@who)` or `UNHEX(REPLACE(@who,'-',''))` fail
  (502, code 100), because the function receives binary.
  The same binding applies to EVERY Guid-shaped parameter, not only the user id: a text key that
  happens to look like a Guid (a job or request id the page made with a uuid generator) reaches
  `WHERE JobId = @job` as 16 bytes and never matches the text column, with no error. Give such
  ids a prefix (`job-...`) or another shape, so they stay text.
  ⚠ **"Guid-shaped" includes 32 bare hex digits** (the .NET `N` format), not only the dashed form
  (measured 2026-11-23). A random 16-byte value written as hex (a password salt, a token, a hash
  prefix) is bound as a Guid, and `CONCAT`, `SHA2` or `REGEXP` over it then fails the whole call with
  the opaque 502 code 100 "The query could not be executed.", which names neither the parameter nor
  the statement. Use another length (24 or 48 hex digits) or a text prefix (`s-`, `t-`) for every
  random value a page sends. A 64-digit hex hash is safe.
- **Where the form gets it.** `@who` is mapped like any input, so the form needs a field that
  holds a user id: a read-only field with a fixed id as its default, or a control the person
  picks a user in. On a public form the visitor has no account, so the id is one the designer
  chose. Whatever is mapped is what the row records: the value is not checked against the caller.
- **UPDATE and DELETE need neither column.** An UPDATE that should record who changed the row
  sets `UpdatedById` the same way.

`form-create`, `form-edit` and `form-set-saved-statement` warn when a query inserts without the
two columns.

## Calling the route from the form's own JavaScript (measured on production, 2026-11-22)

A script the form code installed in the page can call the route itself; no element event is
needed for the call. On a PRIVATE form, signed in as a workspace member:

```js
fetch(webApiBase + '/api/Form/dataStore/query/' + queryId, {
  method: 'POST', credentials: 'include',
  headers: { 'Content-Type': 'application/json', formTemplateWorkspaceId: workspaceId,
             formTemplateId: formId, workspaceId: workspaceId },
  body: JSON.stringify({ parameters: { '@id': 42, '@procesioUserId': userId } }) })
```

- About 95 ms per query in the browser; three in parallel about 100-110 ms; nine in parallel
  about 125 ms (13 queries over 1 to 4 stores, 94 to 400 rows).
- Keep each query wired to SOME event anyway: a designer save drops a query no event runs. One
  hidden button whose click chain holds one QUERY event per query is enough.
- **On a public form the same call works with no sign-in** (measured on production, 2026-11-25): drop
  `credentials` and the `workspaceId` header, send `formTemplateWorkspaceId` and `formTemplateId`, body `{}`. The
  answer carries `Access-Control-Allow-Origin` for the forms origin. Take the API host from the platform's own
  requests in the page (the ones whose host contains `webapi`) rather than writing it into the code, so another
  installation needs no rebuild. Seven parameterless queries in parallel answered in 66-208 ms each; the page was
  ready in 1.2-1.4 s, where the same data through a catalog process took about 1.6 s.
- Nothing ties a parameter to the caller: a user-id parameter is whatever the script sends. Put
  the scope check in the SQL and treat the value as a claim.

## Running a query: parameter names exactly as declared

`POST api/Form/dataStore/query/{queryId}` - the form-runtime route.

- Headers: `formTemplateWorkspaceId`, `formTemplateId`, optional `formInstanceId`.
- Body, optional: `{ "parameters": { "@product": "apple" } }`.
- ⚠ **Parameter names are sent exactly as declared.** An undeclared name is refused, so a
  parameter declared as `@product` is sent as `@product`. A declared name that is left out
  binds **NULL**, with no error.
- **Public form**: works anonymously and runs **as the template owner**. Anyone who can open the
  form can run its queries with any parameter values, so a query on a public form is a public
  endpoint: write it to return only what a stranger may see and to change only what a stranger
  may change.
- **Private form**: needs a signed-in caller who is working in the form's workspace. The normal
  `workspaceId` header must be sent as well, otherwise 403 code 501 "The user is not working on
  the form workspace."; signed out, 403 code 501 "The form template is private."

Response:

```json
{ "columns": [ { "columnId": "...", "name": "Product", "dataTypeId": "...", "isList": false,
                 "isPrimaryKey": false, "isRequired": false, "isSystemColumn": false } ],
  "rows": { "totalItemCount": 1, "pageNumber": 1, "pageItemCount": 1,
            "pageItems": [ { "Product": "apple", "Qty": 3, "Note": "first" } ] } }
```

- Row keys are the store's **column display names**. An alias that differs from a column only by
  case still comes back under the display name.
- For INSERT / UPDATE / DELETE, `totalItemCount` is the **affected-row count** and `pageItems` is
  empty.

| Answer | Meaning |
|---|---|
| 400, statusCode 502, target `query` | an undeclared parameter; a bound Data Store that is no longer available; two result sets ("Expected maximum one table but received 2 tables!"); a statement Data-Store refuses; a timeout ("The query did not finish within the configured time limit.") |
| 404, code 1004 | "Query not found for this form template." - the id is not (or no longer) one of the template's queries |
| 502, code 100 | "The query could not be executed." |
| code 1013 | the Forms or the Data Store feature is switched off on this environment |

## What surprises: values, limits, identity, copies

**Values**

- A JSON string, number, boolean or `null` binds as that value; an object or array binds as its
  JSON text. A date-shaped string stays a string, and MySQL converts it where the statement
  compares it with a date column.
- **An empty string is a value, not NULL.** A blank form field reaches the statement as `''`;
  write `NULLIF(@name, '')` where a blank should mean NULL. A declared parameter that is not
  sent at all binds NULL.
- Supplying one parameter twice is refused (400, code 502). Two spellings of one declared
  parameter (`x` beside `@x`, or `X` beside `x`) pass the save and are refused at every run.
- A statement must not use a parameter's name for its own variable: `SET @x = 1` with a
  parameter `x` becomes a syntax error. The tool derives parameters without the variables a
  script assigns itself (`SET @a = 1, @b = 2`, `SELECT ... INTO @a, @b`, `@a := ...`;
  `dto/form/queries.declared_parameters`), reports those as `script_variables`, refuses an
  explicit `--parameters` that names one, and warns when a stored query declares one.
- In one `SET` with several assignments, a later item does not see an earlier item's variable:
  `SET @u = 40, @v = @u + 1` gave `@v` NULL, while `SET @u = 40; SET @v = @u + 1` gave 41
  (measured 2026-11-30). Use one `SET` per variable that reads another.

**What the statement may do**

- Nothing guards rows. An UPDATE or DELETE without a condition is accepted and does what it
  says, and a statement may set a primary key.
- A script that returns two result sets is refused **after it has run**: its writes are kept,
  only the output is thrown away. Put the row-returning statement last and only once.
- Two result columns with one name collapse, the last one wins. Alias them apart with `AS`.
- A backslash-escaped quote inside a literal and a double-quoted string literal are refused.
  Write a quote as `''` and string literals in single quotes.
- For a statement that returns no rows the count is the rows **matched**, not the rows changed:
  an UPDATE that sets a value a row already has still counts it.
- A statement that names no Data Store runs in the caller's own Data Store database.

**Limits**

- The timeout bounds each row-returning statement, not the script. When it expires, what the
  earlier statements wrote stays. The message is "The query did not finish within N seconds."
- A run is never retried, because a query can write. Retrying from the tool is the caller's
  decision and repeats every write.
- The client must wait longer than the server may run. `form-run-saved-statement` waits the
  query's `timeoutSeconds` (60 when null) plus 30 s, and never less than 120 s. A client that
  gives up first reports a failure for a statement that still commits, and the retry that
  follows writes a second time.
- A row cap, where the deployment sets one, **fails** the request; it does not truncate. The
  default is unlimited, and the form route adds no cap of its own.
- The 1..600 seconds range is the deployment's maximum, 600 unless configured lower.
- Nothing meters or rate-limits the route.
- **Measured from a non-browser client on a public form (2026-11-23, 17 queries, ~90 calls):**
  95 to 140 ms per call for scripts of up to eight statements. In the same scripts these ran
  without trouble: `SHA2`, `RAND()`, `UTC_TIMESTAMP() + INTERVAL n DAY`, `TIMESTAMPDIFF`, `POW`,
  `REGEXP` with `{m,n}` quantifiers, `MOD`, `SET @v = (scalar subquery)`, a text user variable
  compared with a text column (stores created after 2026-11-02), multi-table `JOIN`s with
  aliases, `INSERT ... SELECT ... FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM <same table> ...)`, and a
  `COUNT(*)` over the target table inside `INSERT ... SELECT`. A subquery over the table an
  `UPDATE` changes is stock MySQL error 1093: read it into a user variable first.
- **A public form's queries are public endpoints, all of them.** A maintenance query (a cleanup by
  name prefix, a reset) saved on a public form can be run by anyone who opens the form. Keep
  such statements off the form: run them with the `datastore-*` actions under your own key.

**Who runs it, and when it answers**

- A public form runs the query as the template owner, a private form as the signed-in caller.
  A signed-in person outside the workspace is treated on a public form as the anonymous
  visitor is.
- The template must exist and be enabled (`State`).
- On a private form an owner-scoped caller also needs the `FormInstance.Update` permission. A
  `formInstanceId` is honoured on a private form only for a form admin or the current step
  assignee.
- In a personal workspace a query reaches only the caller's own stores: another person's
  store is refused as not available.

**Copies and saves**

- A save is all or nothing: when one query is refused, nothing is written, the form's content
  included. `null` for `Queries` stores none, exactly like leaving it out.
- A query name is non-blank, at most 128 characters and unique regardless of case.
- A binding whose tag is not in the text is stored as sent and never checked, at save or at run.
  The tag rules (one binding per tag, a table or a column) apply to the tags the text uses.
- **Duplicate** keeps the query ids and the bindings, which still name the original stores.
- **Import does not run the save's checks.** An imported form whose bindings name stores of the
  source workspace is accepted and then refused at every run (400) until each query is re-bound
  and saved. After an import, run every query once.
- A binding whose store or column was deleted is refused at run until the query is saved again
  with a valid binding.

**More run errors**

| Answer | When |
| --- | --- |
| 409, code 1006 "The query violates a unique key constraint." | an INSERT repeats a key |
| 503, code 100 "The Data Store service is currently unavailable." | the service is down |
| 400, code 1005 | the `formTemplateId` header is empty |
| 400, code 1013, the target naming the flag | the Forms or the Data Store feature is off |
| 502 or 500, code 100 "The query could not be executed." | Data-Store failed internally |

A message relayed from the Data Store service arrives as one line of at most 500 characters.

## The tool actions: running a saved statement is a write

| Action | Does |
|---|---|
| `form-get-queries --form-id` | read the queries and which elements run each |
| `form-set-saved-statement --form-id --name ...` | add or change ONE query in place; checks it, saves, reads back. The SQL may name its stores and columns as `{{ds:Store}}` / `{{col:Store.Column}}`, as in a Query Store node: they become tags and bindings, so no column id is copied by hand |
| `form-delete-saved-statement --form-id --query-id` | remove one; refused while an event still runs it, unless `--allow-referenced` |
| `form-run-saved-statement --form-id --query-id --params` | run one through the runtime route, after checking the parameter names against the declared ones |

⚠ **Running a saved statement is a write.** The stored SQL can be an INSERT, UPDATE or DELETE and
the action name cannot say which, so the reversibility gate classes every run as irreversible
(data loss) and asks for approval. For the same reason the write and run actions are named
`saved-statement`, not `query`: the gate treats the word `query` in an action name as a read.

## Writes from saved queries: validator, atomicity, binding and value formats (measured 2026-11-29)

Measured on Main-PROD against Data Store on MySQL 8.0.46, building an app whose form writes its own data through saved queries.

1. **A statement validator runs before the script.** Allowed statement types: `SELECT, WITH, INSERT, REPLACE, UPDATE, DELETE, SET`. Refusals arrive as 400 code 502 before any statement runs, so nothing is written: "Statement type 'SHOW' is not allowed. Allowed statement types: SELECT, WITH, INSERT, REPLACE, UPDATE, DELETE, SET."; "Statement 1: Statement type 'START' is not allowed. Session, transaction, lock, and prepared-statement control is not available in queries."; "Statement 1: SET can only assign user variables, as in SET @name = value. Session settings and system variables cannot be changed in a query." (seen for `SET autocommit = 0`).
2. **System schemas are refused**: any reference to `information_schema` or `mysql` answers 400 code 502 "References to system schemas are not allowed in queries." Column types and loaded time zones cannot be inspected from a query.
3. **No transactions, but each statement is atomic.** A multi-row `INSERT ... SELECT` with one duplicate key writes zero rows; a later failing statement leaves the earlier ones committed. To write a header and its lines safely: put the lines under a new version number with one statement, then flip the header with `WHERE versiune = @v`, then delete the new lines when `ROW_COUNT()` of the flip was 0. Proven with forced overlapping saves.
4. **Guid columns are `BINARY(16)` in .NET `Guid.ToByteArray()` order** (the first three groups little-endian). `BIN_TO_UUID(col)` returns the wrong text and `col = UUID_TO_BIN('<text>')` never matches, both without an error. Text from binary: `LOWER(CONCAT_WS('-', HEX(REVERSE(SUBSTR(c,1,4))), HEX(REVERSE(SUBSTR(c,5,2))), HEX(REVERSE(SUBSTR(c,7,2))), HEX(SUBSTR(c,9,2)), HEX(SUBSTR(c,11,6))))`. Binary from text `t` (36 characters with dashes): `UNHEX(CONCAT(SUBSTR(t,7,2), SUBSTR(t,5,2), SUBSTR(t,3,2), SUBSTR(t,1,2), SUBSTR(t,12,2), SUBSTR(t,10,2), SUBSTR(t,17,2), SUBSTR(t,15,2), SUBSTR(t,20,4), SUBSTR(t,25,12)))`. Needed for ids that travel inside JSON (JSON_TABLE input, JSON_OBJECT output). A Guid-bound parameter compares with the column directly (`col = @id`).
5. **The answer turns every `BINARY(16)` value into Guid text**, alias or not (a parameter echoed back with `SELECT @s` came back with dashes). Inside `JSON_OBJECT` the same value becomes `"base64:type254:<base64>"`.
6. **"Guid-shaped" means anything .NET `Guid.TryParse` accepts**: 32 hex digits without dashes, dashed, in braces, in parentheses, any case. All bind as 16 bytes, so `SHA2(@token, 256)` hashes the bytes and `CAST(@token AS CHAR)` gives NULL. 64 hex digits, base64url or a prefixed value (`s_...`, `0x...`) stay text. This applies to session tokens, not only to ids.
7. **JSON numbers bind as exact decimals; numeric strings go through doubles.** `@f * 3` with `10.01` gives 30.03; `ROUND(@q*@p*@k/100, 2)` is 5.01 with numbers and 5.00 with the same values as strings. An array or object parameter binds as indented JSON text, and JSON_TABLE reads it with no CAST.
8. **ROUND on a DOUBLE is half to even on the scaled double**: `ROUND(5.005, 2)` on a Double column = 5.00, `ROUND(CAST(0.125 AS DOUBLE), 2)` = 0.12, `ROUND(CAST(2.5 AS DOUBLE), 0)` = 2. Round money as `ROUND(CAST(x AS DECIMAL(20,6)), 2)`, which rounds half up.
9. **`ROW_COUNT()` also counts matched rows** (an UPDATE to the value a row already has returns 1), the same rule as the write count. `INSERT ... ON DUPLICATE KEY UPDATE` that updates reports 2.
10. **User variables last one call.** The service reuses pooled connections (the same `CONNECTION_ID()` across calls) and resets them in between: a variable set in one call was NULL in the next, every time. Parallel calls run concurrently on separate connections (4 x `SLEEP(1)` = 1.05 s).
11. **INSERT needs only `CreatedById` and `UpdatedById`.** `CreatedOn` and `UpdatedOn` take a server default (UTC) when the statement leaves them out.
12. **Session facts**: `time_zone` SYSTEM = UTC, so `NOW()` = `UTC_TIMESTAMP()`; named time zones are not loaded (`CONVERT_TZ(x, 'UTC', 'Europe/Bucharest')` is NULL; offsets such as `'+02:00'` work); `sql_mode` ONLY_FULL_GROUP_BY, STRICT_TRANS_TABLES, NO_ZERO_IN_DATE, NO_ZERO_DATE, ERROR_FOR_DIVISION_BY_ZERO, NO_ENGINE_SUBSTITUTION; REPEATABLE-READ; autocommit 1; `utf8mb4_0900_ai_ci`; `div_precision_increment` 4; `max_allowed_packet` 1 GB; **`group_concat_max_len` 1024**, so GROUP_CONCAT cuts long lists without an error (use JSON_ARRAYAGG).
13. **Value formats.** A DateTime column comes back `YYYY-MM-DDTHH:MM:SS` with no zone; inside JSON it is `YYYY-MM-DD HH:MM:SS.ffffff`. Booleans are `true`/`false` as columns and `0`/`1` inside JSON. A Json column comes back as JSON text at the top level and nests as JSON inside `JSON_OBJECT`. `CAST('2026-11-29T10:00:00.123Z' AS DATETIME(3))` is accepted, and `'...+02:00'` is converted to UTC.
14. **Errors are a JSON array** `[{statusCode, value, target}]` with the HTTP status. A duplicate key from a saved query: 409, 1006 "The query violates a unique key constraint." (the REST row insert says "A row with the specified key already exists.", target `data_store`). A REST batch with one duplicate writes nothing. A composite key is enforced on the whole tuple.
15. **Latency**: about 45 ms median per saved query from a client with a 32 ms round trip, whatever the statement (reads, 50-row JSON_TABLE inserts, guarded multi-statement saves); 500 rows in 139 ms, 2000 rows in 216 ms. The same insert through a one-action Query Store process: 166 ms median plus a process instance per run.
16. **The REST row viewer shows `CreatedById` / `UpdatedById` as the user's display name**, not the id that SQL sees.
17. **Tool gaps found:**
    - (closed 2026-11-30) `form-add-element` could not wire a QUERY event, because its build context held no saved queries. It now reads them from the live template, where a GET keeps them at the top level (`form["queries"]`, not inside `Data`), and resolves the event's maps against the live form, so the control and its event land in one save.
    - (closed 2026-11-30) `form-set-saved-statement` without `--parameters` declared every `@name` in the SQL, script variables included (`SET @u`), which broke the script. It now leaves out every assigned name (SET lists, `INTO @a, @b`, `@a :=`); a tool that builds saved statements for its own forms should call the same helper (`dto/form/queries.script_variables`) rather than parse `SET` itself.
18. **Measuring from Python on Windows**: each new HTTPS connection from a cold `requests` session can take over a second, so a parallel test run on a cold pool shows 1.3-1.8 s answers that belong to the client. Warm one connection per worker first.

## MySQL traps in saved queries and Query Store: dates, NULLs, booleans, collation, paging (measured 2026-11-29)

Measured on Main-PROD (Data Store on MySQL 8.0.46) while building an app whose pages read and write through saved queries and whose processes use Query Store. Both run on the same engine, so each rule holds for Query Store too. "Item N above" means the section "Writes from saved queries".

**Dates and times**
- `CAST(NULLIF(@d, '') AS DATETIME)` is NULL for a valid `'2026-03-01'` in a SELECT or a SET, so a date filter or a "today" default written that way is ignored without an error. Inside an INSERT or UPDATE the same expression fails the whole statement with 400 code 502 "One or more values are incompatible with the column type.", and the error names neither the column nor the statement (find it by running prefixes of the script). `CAST(@d AS DATETIME)` and `CAST(CAST(NULLIF(@d, '') AS CHAR) AS DATETIME)` work. A safe pattern: check the shape with `REGEXP '^[0-9]{4}-[0-9]{2}-[0-9]{2}'`, convert with `CAST(LEFT(@d, 10) AS DATETIME)` in a `SET` at the top, and let the statements use the variable.
- A user variable set from a DATETIME holds a string, so `@d <> DATE(@d)` is always true. Compare strings of the same format, or cast again.
- `UTC_TIMESTAMP()` writes whole seconds and `UTC_TIMESTAMP(6)` keeps microseconds (DATETIME columns hold them). Rows written in the same second do not order: `ORDER BY created DESC LIMIT 1` returned the replaced row instead of the new one. Write `UTC_TIMESTAMP(6)` where rows are ordered by time, and add a deterministic tie-break. A test that cuts a time window at a timestamp read with microseconds misses a row written with whole seconds in that same second: cut on whole seconds, one second early.

**NULLs, booleans, type coercion**
- `JSON_UNQUOTE(JSON_EXTRACT(j, '$.k'))` returns the text `null` for a JSON null. `JSON_UNQUOTE(NULLIF(JSON_EXTRACT(j, '$.k'), CAST('null' AS JSON)))` gives SQL NULL and keeps a real string "null". JSON_TABLE already turns a JSON null into SQL NULL for a DECIMAL column, and `NULL ON EMPTY` covers a missing key.
- `JSON_EXTRACT(j, '$.flag') = TRUE` is false for JSON `true`. Read a flag as `COALESCE(JSON_UNQUOTE(JSON_EXTRACT(j, '$.flag')) IN ('true', '1'), FALSE)`.
- A user variable compared with literals of mixed types is coerced: `@a IN (1, '1', 'true')` is TRUE for `@a = 0`, because 'true' becomes 0. Compare as text: `CAST(@a AS CHAR) IN ('1', 'true')`.
- A boolean built from a comparison with NULL is NULL, and `NOT NULL` is NULL too, so a guard such as `WHERE @ok AND NOT @blocked` writes nothing and raises nothing. Wrap each flag in `COALESCE(..., FALSE)`.
- A text result comes back base64 when a NULL user variable types its expression as binary: after `SET @x = NULL`, a `CASE` or `COALESCE` over `@x` returned "T0s=" for "OK", and a CONCAT with a NULL variable did the same. Assign `CAST(NULL AS CHAR CHARACTER SET utf8mb4)`, and wrap variables in `CAST(@v AS CHAR)` inside CONCAT. The Guid-column cause of the same symptom is in PROCESIO-QUERY-STORE-NOTES.md.
- Booleans inside `JSON_OBJECT` / `JSON_ARRAYAGG`: a comparison gives 1/0, while `IF(cond, CAST('true' AS JSON), CAST('false' AS JSON))` gives true/false. A computed boolean column at the top level also comes back 1/0; item 13 above (true/false) holds only for a Boolean store column.

**Guids and ids**
- A Guid-shaped parameter compared with a String column that holds guid text never matches, because the parameter is bound as 16 bytes. Turn it into text first with the expression in item 4 above.
- Writing a Guid-shaped parameter into a String column fails the statement with 400 "One or more values are incompatible with the column type." (measured 2026-11-30). For a value that only sometimes looks like a guid (an id from another system, typed by a person), send it with a prefix that breaks the shape (item 6: a prefixed value stays text), such as `'t:' + value`, and strip it at the top of the script: `SET @v = NULLIF(TRIM(IF(@p LIKE 't:%', SUBSTRING(@p, 3), @p)), '')`. The expression in item 4 fits only a value that is always a guid. A guid inside a JSON parameter is not bound as bytes and needs neither.
- Ids drawn in SQL with `RANDOM_BYTES(16)` into a Guid column round-trip: the answer renders them as Guid text, and a later call binds that text back in the same byte order. Only ids written as text by hand need the byte-order expressions.

**Collation**
- Values that come out of JSON functions (JSON_TABLE string columns, JSON_UNQUOTE) are `utf8mb4_bin`. Compared with a store column they can raise a collation mix, and they compare case- and accent-sensitively. Add `COLLATE utf8mb4_0900_ai_ci` to the JSON-side value, after which "acme srl" equals "ACME SRL". Lower-case the text before a REGEXP that must ignore case.
- The store collation `utf8mb4_0900_ai_ci` makes a secret comparison case-insensitive. Compare tokens with `col = @t AND BINARY col = BINARY @t`. The same collation gives "same name, ignoring accents and case": `CONVERT(x USING utf8mb4) COLLATE utf8mb4_0900_ai_ci`.

**Validator and parser**
- The validator refuses double-quoted string literals and backslash-escaped quotes with 400 code 502 "The query reads differently depending on the server's SQL mode. Avoid backslash-escaped quotes and double-quoted string literals...". An escaped backslash (`'\\'`) passes.
- A backslash escape inside a REGEXP literal (`'\\{'`) failed at run time (502 code 100); a character class (`'[{]'`) works. POSIX classes are Unicode-aware: `'[{][[:alnum:]_]+[}]'` matches a placeholder that contains accented letters.
- `FROM DUAL LEFT JOIN t ...` is a syntax error. For one row whether or not `t` matches, write `FROM (SELECT 1 AS x) one LEFT JOIN t ...`.
- `LIMIT` takes a bound parameter (`LIMIT @n` works, parameters are real placeholders) but not a user variable or an expression. For paging in one call, compute `ROW_NUMBER() OVER (ORDER BY ...)` and `COUNT(*) OVER ()` in a derived table and filter on the row number: the page and the total come back together. For a sort chosen by a parameter, compute a text key and a numeric key with `CASE @sort ...` in the inner table and order by `CASE WHEN @desc THEN k END DESC, CASE WHEN NOT @desc THEN k END ASC`.

**Writes**
- In a single-table `UPDATE ... SET a = ..., b = f(a)`, MySQL evaluates left to right and `f(a)` sees the NEW `a`. Read the old value into a variable before assigning it.
- A guard that reads the table being written (`WHERE d = (SELECT MAX(d) FROM same_table ...)`) runs in an UPDATE or DELETE when the MAX sits in a derived table, `(SELECT t.m FROM (SELECT MAX(d) AS m FROM ...) t)`, with no error 1093.
- `INSERT IGNORE` works in saved queries and in Query Store. A duplicate key becomes `ROW_COUNT() = 0` instead of an error, which turns an idempotency check (an event id seen once, one row per key) into a plain branch.
- Copy-on-write lines with a guarded header flip (item 3 above) can carry the header's derived values too: compute the totals from the lines just written (`SET @sub = (SELECT SUM(...) FROM ... WHERE lines_version = @new)`) and write them in the same guarded UPDATE that flips the header. A save that loses the race deletes its own lines and leaves the header as it was.

**Order**
- `GROUP_CONCAT` order is not stable. When a derived text must equal what another producer computes (an import script, the page), give it an `ORDER BY`.
- JSON objects lose their key order once stored as JSON, because MySQL sorts the keys. Pass ordered data as arrays.
- `NOT EXISTS (SELECT 1 FROM words WHERE LOCATE(w, col) = 0)` lets through every row whose `col` is NULL: LOCATE gives NULL and the comparison is not true. Wrap derived search columns in COALESCE.

**Recipes that ran**
- Validate a tree before writing anything by joining `JSON_TABLE(@lines, ...)` to itself: the row, its parent by id, and the previous row by its `FOR ORDINALITY` position. One SELECT checks "a child sits under a parent of the right type, right after its parent or a sibling", and `JSON_ARRAYAGG` of the failures is the error detail.
- Normalise a list held in JSON: `JSON_TABLE(@x, '$.list[*]' COLUMNS (i FOR ORDINALITY, v VARCHAR(100) PATH '$.value', p JSON PATH '$.primary'))`, `REGEXP_REPLACE(v, '[^0-9+]', '')` for phone numbers, "the marked one, else the first" as `ROW_NUMBER() OVER (ORDER BY marked DESC, i) = 1`, and `JSON_ARRAYAGG` from a derived table ordered by `i` to rebuild it.
- A change log in one statement: keep the row as `JSON_OBJECT(...)` before (`@old`) and after (`@new`) the write, then `JSON_OBJECTAGG(k.f, JSON_OBJECT('old', ..., 'new', ...)) FROM JSON_TABLE(JSON_KEYS(@new), '$[*]' COLUMNS (f VARCHAR(64) PATH '$')) k WHERE NOT (JSON_EXTRACT(@old, ...) <=> JSON_EXTRACT(@new, ...))`, with the path `CONCAT('$.', k.f)`, lists exactly the fields that changed.
- A row kept in a user variable is text, because a user variable holds no JSON type: after `SET @old = JSON_OBJECT(...)`, a history row written as `JSON_OBJECT('old', @old)` stores the inner object as a JSON string (measured 2026-11-30). Parse it on the page before comparing fields, and normalise the booleans inside (`1` against `true`, see the boolean rules above), or nest it with `CAST(@old AS JSON)` (plain MySQL; the page-side parse is what was measured).
- A flag the page must not be able to fake (such as "checked with the tax authority"): the process that calls the authority logs the call and its answer, and the save query accepts the flag only when that log holds a successful answer for the same key from the last 24 hours.

**Working next to other builders**
- Iterate on a saved query without republishing the shared form: save the expanded SQL on a private scratch form with `form-set-saved-statement --query-id <the same id> --bindings ... --parameters ...`, run it there (about 50 ms per call from an in-process client), and put it on the real form only once it passes.
- A saved statement on a shared console form is a shared resource. Two scripts that each create statements by name and delete them afterwards delete each other's. Give concurrent scripts distinct names, or do not delete while another one runs.
