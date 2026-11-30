# PROCESIO `Node` (NodeJS) sandbox - module whitelist & I/O mechanics

What the platform's **`Node`** action (`e0fc20c3-e333-554c-a062-f64894db51dd`) can and
cannot `require`, how data enters and leaves it, and the consequences for building file
outputs. Probed live against a NodeJS `Node` action (`Timeout` 60–300; top-level `return`
sets the result). Reuse these facts before designing any Node-heavy flow (grouping,
dedupe, report/file generation) - they decide the whole architecture.

## Module availability - the sandbox is heavily locked down

Probed `require()` for each; **every external npm module failed** with
`Cannot find module '<name>'`:

| Probed | Result |
|---|---|
| `xlsx`, `exceljs`, `xlsx-populate`, `write-excel-file`, `node-xlsx` | ❌ not installed |
| `fast-xml-parser`, `xmlbuilder2` | ❌ not installed |
| `jszip`, `pako` | ❌ not installed |

Builtins are almost all blocked. Two are present:

| Builtin | `fs` | `zlib` | `buffer` | `child_process` | `os` | `path` | `crypto` | `https` |
|---|---|---|---|---|---|---|---|---|
| Available | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

> **NETWORK GONE (measured on prod 2026-11-22).** `require('https')` still resolves, but the
> Node engine has no DNS: `https.request` to three hosts (the client's Redmine, `api.github.com`,
> `www.google.com`) all failed with `getaddrinfo EAI_AGAIN` within milliseconds. The Python V2
> engine refuses the socket module outright (`ImportError: import of 'socket' is not allowed in this
> sandbox`). So **no scripting step can reach the network**; every outbound call goes through
> `Call API`. A per-request secret (one person's API key) travels in a `Call API` request header
> bound to a variable (`Request Parameters` -> `headers[].value: "<%N%>"`), on a credential with no
> authentication that carries only the base URL. Probe set recorded here so the result is not
> over-read: one GET per host, from a Node action and from a Python V2 action, no proxy settings.
> The cause, in node-engine's source: v1.11.0's Landlock policy blocks `/etc/resolv.conf`.
> node-engine v1.12.0-rc.1 (PRC-6084, a pre-release on 2026-11-30) lets it through; when a stable
> v1.12 reaches prod, re-run the probe before relying on either rule.

`process` is also restricted - reading `process.version` throws
`Cannot read properties of null (reading 'version')`. **Rule: assume a Node action has the
JS language plus `crypto` and `https`, and nothing else until probed.** No filesystem, no
`Buffer`, no compression, no shelling out, no npm. Guard any `process`/global reference in a
`try/catch` or it aborts the whole action.

> **CORRECTED 31/08/2026.** This file previously read *"only `crypto` is present"* and
> *"assume a Node action has the JS language + `crypto` only"*, while
> [PROCESIO-API-NOTES.md](PROCESIO-API-NOTES.md) recorded, from its own live probe, that
> **`require('https')` also works** and that an async `return new Promise(...)` resolves.
> Both were live-probe records, neither cited the other, and the narrower falsified rule sat
> in the file a reader opens to look module availability up. **The lesson generalises: a
> probe result states what was probed, not what exists.** `https` was never in this file's
> probe set, so its absence from the table was an untested gap being read as a negative
> result. When a note says "only X is present", record the probe set beside it.

## Consequence for Excel: build the .xlsx in pure JS (no library)

Because there is **no `Buffer`/`zlib`/xlsx lib**, and because the catalogue's `XLS To XLSX`
converter **rejects** SpreadsheetML 2003 (verbatim: *"The supplied data appears to be a raw
XML file. Formats such as Office 2003 XML are not supported"*), the only way to emit a
genuine **single-file, multi-sheet** `.xlsx` is to author the OOXML package by hand inside
the Node action:

- Build each part's XML as a string (`[Content_Types].xml`, `_rels/.rels`,
  `xl/workbook.xml`, `xl/_rels/workbook.xml.rels`, `xl/worksheets/sheetN.xml`), using
  `t="inlineStr"` cells so no `sharedStrings`/`styles` parts are needed.
- Pack them into a **ZIP with STORED (method 0, uncompressed) entries** - a stored ZIP
  needs only CRC-32 (implementable as a pure-JS table) and correct local-header /
  central-directory / EOCD byte layout; **no compression, so `zlib` is not required**.
- UTF-8-encode strings by hand (no `Buffer`), CRC-32 by hand, base64-encode the byte array
  by hand, then feed that base64 to the catalogue action **`Base64 To File`**
  (`6fad5599-…`) → a real `.xlsx` File (MIME
  `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`).

This was verified end to end (openpyxl re-opened the result: correct sheet names, string
headers, numeric cells typed as numbers). It is the **preferred multi-sheet path** - one
file, real sheets, only two actions (`Node` + `Base64 To File`) - and beats the fallbacks:
`Export To XLSX` writes **one sheet from a list**; `Create Workbook`/`Insert Sheet` create
only **empty** sheets (no catalogue action writes data into an existing sheet). A reusable
pure-JS writer (`AAT_XLSX.build(sheets)`) lives with the VAT-reconciliation build assets.

## How data ENTERS a Node - `<%N%>` injection, materialised

A Node reads flow variables only through **`<%N%>` placeholders in the `Code`** (bind the
`Code` param with `{template, vars:[...]}`; index is global across the action's params):

- A **list/object** variable injects as its **actual JSON value** - `var rows = <%0%>;`
  yields the real array/object (verified: a parsed CSV list arrived as a JS array of
  objects). So one Node can consume several upstream datasets at once.
- A **string** variable injects as a **bare, unquoted token** - you must quote it yourself:
  `var p = "<%1%>";`. Consequently a caller-controlled string is injected into source
  before your code runs; treat it as untrusted (a stray `"` breaks the script). Prefer
  passing untrusted text inside a JSON list/object channel (JSON-escaped) rather than as a
  raw quoted scalar.
- An **optional number** with no value injects as **nothing** (`var t = <%5%>;` →
  syntax error). Give optional numeric inputs a default, or don't inject them.

## How data LEAVES a Node, and why you often need extractor Nodes

A Node has exactly three output props: **`Single Result`** (scalar/object, raw - no
wrapper), **`List Result`** (list), **`Error`** (string; note scripting errors are also
reported here, they do **not** take the error port). `Javascript` instead wraps as
`{result: v}` - prefer **`Node`** for clean typed output.

**Attribute-path binding does NOT work on a generic Json/Object variable.** Binding a
downstream param to `{var:"bundle", path:["reportHtml"]}` fails BE validation with
`Error converting value "reportHtml" to type 'System.Guid'` - the platform expects the
attribute to be a **DataModel attribute GUID**, which a schemaless Json object doesn't
have. So you cannot fan a single Node's object result out to several consumers by sub-path.
Two ways around it:

1. **Extractor Nodes** (used here): the producing Node returns the whole bundle to a
   process var; a tiny Node per consumer injects the bundle and `return`s the one field it
   needs as a clean `Single Result`, which binds directly. Cheap and reliable; keep large
   strings (HTML, base64) out of the re-injected bundle so they aren't serialised N times.
2. Define a **DataModel** (`datatype-create`) for the bundle so its attributes have GUIDs,
   then `{var,path}` binding resolves.

## CSV reading - `Read Range from CSV`, not `File To JSON`

`File To JSON` (`fd9d7d38-…`) **rejects non-JSON**: `File extension should be '.json',
found => .csv`. Use **`Read Range from CSV`** (`9c9cc774-…`): params `CSV file` (file),
`Range` (e.g. `A1:Z1000` - clips to actual data, no empty padding), `Values` (output). It
returns a **list of row objects keyed by column letter** (`{A,B,C,D,…}`), **row 0 is the
header row**, and numeric-looking cells arrive as **JS numbers**. Read the header row to map
column-name → letter so the flow is robust to column reordering and can detect optional
columns.

## `crypto` inside the sandbox: typed arrays from the script are rejected, `Buffer` is reachable (measured 2026-11)

- **A `Uint8Array` built in the script is not a TypedArray to `crypto`.** The script runs in its own
  context, so `crypto.scryptSync(pw, new Uint8Array(...), ...)` fails with `The "salt" argument must be
  of type string or an instance of ArrayBuffer, Buffer, TypedArray, or DataView. Received an instance of
  Uint8Array`. The same holds for any `crypto` call that takes bytes (`timingSafeEqual`, `createHmac` keys).
- **`Buffer` is not a global, but its class is reachable** through any value `crypto` returns:
  `const Buf = crypto.randomBytes(1).constructor; const salt = Buf.from(hex, 'hex');`. Values that
  `crypto` returns (`randomBytes`, `scryptSync`, digests) are real Buffers and keep `.toString('hex')` /
  `.toString('base64')`.
- **Cost:** `crypto.scryptSync(password, salt16, 64, {N: 16384, r: 8, p: 1, maxmem: 64 MB})` took 55 ms in
  a Node action, so password hashing in a form-facing process fits well inside a normal run.
- Compare secrets in constant time on the hex strings (XOR over every character) when you cannot get two
  Buffers of equal length into `timingSafeEqual`.

## How much data a Node step takes (measured 2026-11-22)

A Node step ran with a 3,000,000-character string injected into its code, and a process run whose
payload was 5.9 MB was accepted and finished. Python V2, by contrast, refuses a request over 64 KB
(code and data together; see PROCESIO-API-NOTES). Work that needs a large input at once (comparing
every record with every other, scoring a query over a whole index) belongs in a Node step.

**Rows of a Query Store keep a store column's spelling when they reach a Node step.** An alias that
equals a column name ignoring case (`id` for a column `Id`, `subject` for `Subject`) comes back
spelled as the column; an alias that matches no column comes back as written. Read such rows through
a lower-case key map (`Object.keys(r).forEach(k => o[k.toLowerCase()] = r[k])`) instead of `r.id`.

**A variable is pasted into the code, so arbitrary text cannot travel in one.** A string- or
json-typed variable holding plain text (Markdown with backticks and quotes) makes the step fail with
"Invalid or unexpected token". Bind the text as a Query Store parameter (`SELECT @text AS t`) and give
the Node step the result rows: rows arrive JSON-escaped. Related: Call API returns a text response
(e.g. a Markdown download) in Response Body; Response File is filled only for binary content.

