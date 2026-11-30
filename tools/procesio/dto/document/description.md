# Document Template sub-tool

Create/edit a PROCESIO **document template** - HTML with `<%placeholder%>`
variables, rendered to PDF/DOCX by the **Generate Document** action in a process.

## Config

```json
{
  "name": "Invoice",
  "body": "<div>Hello <%clientName%>, your total is <%total%>.</div>",
  "pageSize": "A4",
  "orientation": "portrait",
  "variables": [
    {"name": "clientName", "type": "string"},
    {"name": "total", "type": "double"}
  ]
}
```

- **body** - author it as raw HTML; reference variables with `<%name%>` (default
  delimiters, overridable via `placeholderStart`/`placeholderStop`). The builder does
  NOT store it raw - it mirrors PROCESIO's document editor: HTML-entity-encoded
  (`&lt;%…%&gt;`) and collapsed to a single line. That editor format is what lets the
  renderer's DOM walk recognise and clone a repeating list `<tr>`; a raw multi-line body
  pushed via the API renders list cells as "Unknown" (see `_encode_body` in `builder.py`).
- **variables** - `DocumentVariableDto`. `type` (primitive) or `model`; `isList`,
  `isInput` (default **false** - template vars are destinations FILLED BY Generate
  Document, not flow inputs; `isInput:true` stops the designer expanding a `list<model>`
  var's attributes, so the repeating table can't bind), `isOutput`.
- **orientation** - `portrait` (0) or `landscape` (1). **pageSize** - e.g. `A4` (valid values
  below).

## API contract (verified live 2026-06-24)

- **Create:** `POST /api/DocumentTemplate` - client-supplies `id`, returns empty.
- **Get:** `GET /api/DocumentTemplate/{id}`.
- **Edit:** `PUT /api/DocumentTemplate`.
- **Delete:** `DELETE /api/DocumentTemplate/{id}`.

## Using a document in a process

Add a **Generate Document** action: bind "Select Document Template" to the template
id (REQUIRED - without it the action 502s "Missing document information"; the
`HTML string` property is an OUTPUT, not an input), map the template variables via
"Map Document Data", choose "Save document as" (PDF=1/HTML=2) and "File Name", and
capture "Document Output" into a File variable. Run the process and read the output
file from the instance (`GET /api/File/download`).

## Scalar binding works; list-bound repeating tables ALSO work

**Verified live:** scalar `<%name%>` placeholders bind and render correctly; the
designer shows them as resolved chips. Bind a body image with `<img src="<%url%>">`.

**Repeating tables over a `list` model work too** (proven by the Round 12 decisive
render test in `PHASE4-E2E-NOTES.md`). A single `<tbody><tr>` whose `<td>`s carry
`<%listVar.attr%>` placeholders (`<%hits.title%>` -> `<%hitsId.attrId%>`) is cloned
once per list element - that one `<tr>` IS the repeating syntax. The fresh-model run
emitted one row per list item (3 hits -> 3 rows), zero "Unknown".

**Put the header row in `<thead>` and the repeating `<tr>` in `<tbody>`.** Generate
Document fails a list table whose header row sits in `<tbody>` with "Sequence contains no
elements" (checked at v3.0.0, 2026-10).

**Feed the typed list - no scripting required.** Declare a process variable typed as
the item model with `isList:true` and a `DefaultValue` that is a JSON array of
objects (or supply any already-populated list var); it hydrates into the typed list
at runtime. In the Generate Document `docMap`, map the doc's list variable to that
process list variable with `destination.attribute = null` - one mapping binds the
whole list to the table.

**Critical - create the data model with ALL attributes up front (`POST /api/DataTypes`).**
The earlier "Unknown" / `Unable to find attribute <id>` failures were NOT a platform
limit - they were a stale compiled model. Attributes added later via the
`/api/DataTypes/attribute` edit path are MISSING from the runtime's COMPILED model,
so the designer renders those cells as "Unknown" chips and Generate Document throws
`Unable to find attribute <id> ... ensure the data model attributes are defined
correctly` at render time. A model created with every attribute in the initial
`POST /api/DataTypes` compiles correctly and renders. (Round 12: a fresh 6-attribute
model + identical `<%hits.attr%>` table -> status 50, valid PDF, all rows; the
original attribute-edited model -> status 40, attribute-resolution error.)

**HTML-string shell - still a valid alternative** (use when the layout itself is
fully dynamic, not just the rows):
1. A document = a single `<%htmlContent%>` placeholder (one `string` variable).
2. A Scripting action builds the FULL HTML (header, table rows, image) as a string,
   output into an envelope model `{result: string}` (a JS output is wrapped
   `{result: v}`, and `result` maps cleanly only when it is a **primitive**).
3. Generate Document `docMap`: `htmlContent <- {var: htmlEnv, path: [result_attr_id]}`.
The `<%htmlContent%>` placeholder substitutes the raw HTML -> the PDF renders the full
branded layout, table and image. (Proven live: `AAT_BriefShell` + `AAT_Process_SearchGenerate`.)

## The designer re-save normalises the HTML (Tiptap, v3.0.0, 2026-10)

The document designer replaced Froala with **Tiptap 3**. The save payload is unchanged
(entity-encoded `body`, delimiters, `documentPageSize`, `documentPageOrientation`,
`variables`), but saving a template from the UI NORMALISES its HTML, so a body the tool
wrote is not byte-stable once someone opens and saves it in the designer:

- header rows move into `<thead>` (also leading all-`<th>` rows found in `<tbody>`);
- runs of spaces become `&nbsp;`, and empty blocks get a `<br>`;
- `break-*` CSS becomes `page-break-*`;
- `on*`, `srcdoc` and `javascript:` attributes are stripped;
- `<style>`, `<script>`, `<form>` and `<svg>` are kept verbatim as raw HTML;
- placeholders inside attributes or raw HTML are left as written;
- `fr-*` classes are kept (the PDF is still styled with Froala's stylesheet);
- a leaf `<section>` / `<header>` becomes a `<div>`;
- entities are no longer double-decoded.

Compare a template before and after a designer save by these rules, not byte for byte.

**Header, footer and page-number markers.** The body carries them as a LEADING
`<style class="pup-c-template-page-number">`, a LEADING
`<header class="pup-c-template-header" data-height>`, and a TRAILING
`<footer class="pup-c-template-footer">`. Keep each in its position when editing a body.

**Valid `documentPageSize` values** (the config's `pageSize`): `A0`-`A9`, `B0`-`B10`, `C5E`,
`Comm10E`, `DLE`, `Executive`, `Folio`, `Ledger`, `Legal`, `Letter`, `Tabloid`, and `""` (the
designer's Default). An unknown value is silently reset to Default on the next UI save, so the
builder maps a size to its canonical spelling and refuses an unknown one.

## Generate Document pagination (wkhtmltopdf 0.12.6, patched Qt 4.8.7)

The PDF producer field reads `Qt 4.8.7`: Generate Document renders with wkhtmltopdf. Its page
breaking is decided at LAYOUT time on a fixed grid of page heights (verified in the wk_4.8.7 Qt
source, `RenderTableSection::layoutRows` and `RenderBlock` pagination, and in rendered PDFs):

- The designer's header/footer markers do not repeat. For a header and footer on every page, put
  the document in ONE table: `<thead>` = header, `<tfoot>` = footer, `<tbody>` = one row per block.
  The tfoot is painted right after the last row of each page, not at the page bottom.
- A table row that does not fit before the next page line (minus the tfoot height) is pushed whole
  below it plus the thead height. This applies to every row; `page-break-inside: avoid` changes
  almost nothing for rows, and `page-break-*` on a row or cell is not used by this logic.
- A row TALLER than a page is not pushed: it runs across the page line and the repeated thead/tfoot
  are painted over its text, and the last footer falls on an extra, otherwise blank page. A
  heading row followed by a nearly page-tall row ends up alone on its page. So keep every row well
  under a page: cut long content (product sheets, long descriptions) into one row per paragraph,
  list item, table or attribute, and carry a heading inside the first small row it introduces.
- A row's height is measured with line-level pagination struts computed where its cell sat at that
  moment. When the row is then pushed, or the table moves after a forced page break, the cell is
  relaid without the strut but keeps the taller height: white gaps appear between rows mid-page.
  WebKit turns pagination off inside a box that scrolls, so give such cells
  `overflow-y: auto; overflow-x: hidden` (no scrollbar appears when the content fits): row heights
  become exact and the row push alone does the paging.
  The same cure applies to every cell of a page table, not only to long ones: a table whose rows
  fill a page almost exactly was seen to push its final `<tfoot>` onto a page of its own (a page
  holding only the repeated header and footer). With `overflow-y: auto` on the cells the blank page
  went away and nothing else moved.
- Inside a bordered box drawn across several rows (side borders on per-row divs), keep vertical
  margins at zero and use padding: a child's margin collapses out of the div and breaks the border.
- The same image `src` (a data URI) used by several `<img>` elements is stored ONCE in the PDF, even
  when it is painted at different sizes (measured: one image object shared by a small row thumbnail
  and a large picture further on, and the image bytes of the PDF did not change when the thumbnails
  were added). So a thumbnail of a picture the document already shows costs nothing: reuse the large
  data URI with `max-width`/`max-height` instead of embedding a separate small image. The image is
  embedded at its own pixel size (no downsampling to the painted size), so a picture used only small
  is worth downscaling before it goes into the HTML.
- Sizes come out at about 0.8 of their CSS value (the wrapper's smart shrinking): `max-width: 300px`
  paints 180 pt, `22.5mm` paints about 18 mm. Size boxes by measuring the rendered PDF, not from the CSS.
- `page-break-before: always` on a block between two tables starts the second on a new page.
  `@page` margins, page counters ("page X of Y"), CSS transforms and `position: fixed` repetition do
  not work; the only sans font is DejaVu Sans.

**PDF styling is pinned.** Generate Document and HTML to PDF embed the **Froala 5.5.0** CSS in
the PDF, and the HTML-string output links the `froala-editor` package at version 5.5.0 instead of `@latest`. Document
CSS is kept as written, and a `url(data:image/png;base64,...)` is no longer truncated.

## The renderer behind Generate Document: wkhtmltopdf (measured 2026-11-29)

Generate Document renders with **wkhtmltopdf 0.12.6 on Qt 4.8.7** (the NReco wrapper; read from the PDF's producer field). That is an old WebKit, so lay the template out for it, not for a current browser:

- The designer's header, footer and page-number markers (`pup-c-template-*`) are not honoured. The header renders once at the top of page 1, the footer once after the content on the last page, and there are no page numbers.
- `@page` margins, margin boxes and CSS page counters do nothing. `position: fixed` is relative to the whole document, so a fixed element does not repeat on every page.
- A table's `<thead>` (and `<tfoot>`) repeats on every page, absolutely positioned children included. For a band and a watermark on every page, use one flat table and put the band and an absolutely positioned watermark image in its `<thead>`. Avoid nested tables with their own `<thead>`: the repeated headers overlap.
- Inside the repeated `<thead>`, text, borders and backgrounds repeat in place, but images do not behave the same way. An `<img>` in normal flow (a logo in the header) is painted only on the first page of the table, and an absolutely positioned one repeats but lands lower on the following pages, by about the header's height (harmless for a centred watermark, wrong for a logo). For a logo on every page, make it the background of a box of the logo's size: `<div style="height:12mm;width:60mm;background:url(data:image/png;base64,...) no-repeat left bottom;background-size:contain">`. A header built from plain divs (no nested table) was seen to repeat its `<img>`, so check the rendered pages whichever way you build it.
- `page-break-*` on a table row or cell is ignored, and on a block element it works. To break between two tables, put a block with `page-break-before: always` between them.
- No CSS `transform`, not even `-webkit-transform` (a rotated watermark stays flat). Rotate the image itself.
- Fonts: only DejaVu Sans renders.
