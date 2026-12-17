# PROCESIO C# Custom Actions - packaging, whitelist, and the file channel

What the platform documents about the **C# Custom Action** (`.nupkg` upload), and how
that compares with the scripting actions. Everything below is **vendor-documented**,
read from `docs.procesio.com/llms-full.txt`, and is labelled as such: none of it has
been executed against a live instance from this framework. Read
[`PROCESIO-NODE-MODULE-WHITELIST.md`](PROCESIO-NODE-MODULE-WHITELIST.md) for the
sandbox facts that **were** probed live.

## The build contract

- **C# only**, class library, implementing `IAction` from `Ringhel.Procesio.Action.Core`
  with `ClassDecorator` / `FEDecorator` / `BEDecorator` / `Validator` attributes.
- **Target framework (changed in v3.0.0, 2026-10).** The hosts run on **net10.0**. Target
  `net10.0` for a new build (preferred), or multi-target
  `<TargetFrameworks>net8.0;net10.0</TargetFrameworks>`; a `net8.0` package still loads. The
  public docs still say .NET Core 3.1 / net6.0 in places, which is stale, and the earlier advice
  here ("target net6.0, keep 3.1 as the fallback") is withdrawn: Action-Core 2.x ships only
  `net8.0;net10.0`, so there is no net6 build of the core package to compile against. Upload
  runs server-side validations, so a wrong target fails late, at upload, not at build. See
  "Runtime, loader and upload (v3.0.0)" below.
- The core package comes from a **GitHub Packages feed** and needs a GitHub PAT with
  `read:packages`. It is not on nuget.org.
- The `.csproj` must set `CopyLocalLockFileAssemblies`, `GeneratePackageOnBuild` and an
  `IncludeDepsInPackage` target, because **dependencies ship inside the `.nupkg`**.

## Runtime, loader and upload (v3.0.0, 2026-10)

Unlike the rest of this note, this section comes from the platform's own v3.0.0 release
(Action-Core 2.0 / 2.1, Action-Execution v3, Test-Action v2, the Web-Api upload validator), not
from the public docs.

- **Which lib folder loads.** Action-Execution v3 loads the package's `lib/<tfm>` folder closest
  to the host at or below net10.0, so net8, net6 and netstandard packages still load. (Before, it
  probed only netcoreapp3.1 / net6 / net8 and loaded nothing from a net10-only package.)
  Assemblies the host already holds (Action-Core, Newtonsoft.Json) are skipped, so a package
  built against an OLDER Action-Core (1.x, say) binds to the host's 2.1 at run time. One built
  against a NEWER Action-Core does not load at all: see "Action-Core 2.2 and the host version".
- **Multi-targeting passes upload.** The validator reads only the lib folder the host would
  load, so a `net8.0;net10.0` package no longer fails with `MULTIPLE_ACTIONS`. The whitelist,
  the blacklist and the codes are unchanged: `MULTIPLE_ACTIONS`, `FORBIDDEN_NAMESPACE`,
  `FORBIDDEN_ASSEMBLY`, `INVALID_NUGET_PACKAGE`.
- **The one breaking change (Action-Core 2.1):** `AiCredentialsManager`,
  `AiCredentialsConfiguration` and `StructuredOutputMode` moved from namespace
  `...Models.Credentials.API` to `...Models.Credentials.AI_API`. A package compiled against 2.1
  must use the new namespace; a 1.x package that uses the AI credential types may fail to bind
  on a 2.1 host, so rebuild it. The REST and DB credential types did not move.
- **Additive in Action-Core 2.x:** `FeComponentType.Auto = 102`, `FeTextFormat.DATASTORE = 8`,
  and the Azure Storage credential models (`AzureStorageCredentialsManager`,
  `IAzureStorageClient`, `AzureStorageAuthenticationType`). Newtonsoft.Json is 13.0.4.
- **The NuGet store is switchable per environment** (`ActiveNugetStore` = `None` /
  `CodeArtifact` / `GitHub`). With `None`, upload and delete fail with `statusCode` 1013
  (`FEATURE_DISABLED`), value "This feature is disabled on this environment.", target
  `Action Library`; custom-action lists come back empty and the front end hides the feature. So
  an empty custom-action list is not proof that nothing was uploaded: an upload answering 1013
  means the environment has no store. Action-Execution downloads each package from the store
  path recorded on its own template.
- **Packages uploaded to the old store were repointed** by a migration deployed with v3.0.0
  (2026-10-22): a custom action from before October that fails to download carries a stale
  `NugetPath`, and uploading it again fixes it.
- ⚠ **An empty input value becomes null before your `Execute` sees it** (Process-Execution
  v0.25.0 TypeConverter, read in the source). For a REQUIRED non-nullable value type (`bool`,
  `Guid`, an enum) the run fails with "Input 'X' is required but was empty." An optional one
  silently receives `default(T)` (`false`, `Guid.Empty`, `DateTime.MinValue`, the first enum
  member), so declare an optional `DateTime` / `Guid` / enum input nullable. A check box stays
  `bool` with `DefaultValue = false`: a `DefaultValue` on `bool?` fails upload (Error 259).
- **Upload and delete stamp `UpdatedOn` / `UpdatedById`** on the action template.
- **`Credentials_Rest` uploads no longer fail with `TEMPLATE_ERROR`.** A credential type now
  resolves to its ROOT template. Before v3.0.0 a derived template that kept its parent's `Type`
  (the REST API / Prelude template, for one) made every upload whose action had a
  `Credentials_Rest` property fail with `TEMPLATE_ERROR`.
- **Test-Action v2** is .NET 10 only, with no API change: `/api/Actions/test` and
  `/api/Credentials/test` are unchanged.

## Action-Core 2.2 and the host version (2026-11)

⚠ **Never compile against a newer Action-Core than the host holds.** The package fails to load
even if it uses nothing new. The loader skips the package's own copy because the host already
holds an assembly of that name, and .NET won't bind a request for a higher version to a lower
one. You get `FileNotFoundException: Could not load file or assembly
'Ringhel.Procesio.Action.Core, Version=2.2.0.0'` when the action's types are read.

Measured locally against a copy of the Action-Execution v3.1.0 loader, not on prod (.NET 8 SDK,
both Action-Core tags built from source, a stub HTTP client):

| Package compiled against | Uses | Host on 2.1.0 | Host on 2.2.0 |
|---|---|---|---|
| 2.1.0 | nothing new | loads | loads |
| 2.2.0 | nothing new | `FileNotFoundException` | loads |
| 2.2.0 | `CredentialDefaults` | `FileNotFoundException` | loads |
| 2.2.0 | `SetBaseUrl` | `FileNotFoundException` | loads |

- **Upload probably won't catch it.** Web-Api v3.2.0 checks the Action-Core reference by name and
  reads decorators by name, and `ActionFactory.Create` logs the exception and returns null. So
  expect a green upload, then a run-time failure that explains little. That comes from reading
  the source. Nobody uploaded such a package to prod to confirm it, because the store keeps an
  id and version for good.
- **Which version to use:** the lowest one that has the members the connector needs. Since
  2026-11-16 the prod hosts hold 2.2.0, so a connector that uses `CredentialDefaults` or
  `SetBaseUrl` compiles against 2.2.0 and any other stays on 2.1.0 (with Newtonsoft.Json 13.0.4,
  which both need). A host's version is the `Ringhel.Procesio.Action.Core` reference in its
  `Domain.csproj` at its latest stable tag. On-prem and client installations have their own
  hosts and move on their own schedule.
- **What the compiler says when the pin is too low** (measured 2026-11-30 with the .NET 10 SDK,
  both tags built from source): `CredentialDefaults = ...` on an `[FEDecorator]` fails with
  CS0246 "The type or namespace name 'CredentialDefaults' could not be found", not CS0117, and
  while it stands the compiler reports nothing from method bodies, so other errors appear only
  after it is fixed. `Credentials.SetBaseUrl(...)` fails with CS1061. The same code compiles
  clean against 2.2.0. A fixer that keys on "does not contain a definition for" misses the
  attribute case.

Action-Core 2.2.0 (tagged 2026-11-03) only adds members, and a 2.1.0 package keeps working on a
2.2.0 host:

- **`APICredentialsManager.SetBaseUrl(url)`** points a REST credential at another host before
  requests go out, updating `CredentialConfig` and `Client` together. The URL must be absolute
  http or https (otherwise `ArgumentException`), a trailing slash is dropped, and the stored
  credential doesn't change. ⚠ The credential's token, API key or basic authentication goes to
  whatever host you set. `IHttpClient.SetBaseUrl` has a default body that throws
  `NotSupportedException`, so a custom client must implement it.
- **`FEDecorator.CredentialDefaults`** prefills the New Credential form opened from a credential
  property. It is a JSON literal or the `nameof` of a const string on the action, 4096 characters
  at most. `properties` is keyed by the template's `be_id`, and a radio or select takes the
  option's `be_value`. `connectorType` (1 to 50 characters) becomes the credential's `label`, and
  the dropdown then lists only credentials with that label. Never put a secret here: the value is
  stored and served unencrypted.

On prod since 2026-11-16: Action-Execution v3.2.0, Process-Execution v3.2.0, Web-Api v3.3.0
(upload codes 270 to 273) and Test-Action v2.2.0 all reference Action-Core 2.2.0
(`procesio-release core-pins` says `can_move`), and the designer (user-playground v1.117.0+) fills
the New Credential form from `CredentialDefaults` and filters the dropdown by label. Measured
2026-11-30: a builder-generated package compiled against the published 2.2.0, with `CredentialDefaults`
on its REST credential, uploaded, came back with `credentialDefaults` on that control in
`GET /api/Actions/node?getFullAction=true&isCustom=true`, and ran inside a process with exact outputs.
How date-like strings travel into such an action (the run payload and node literals rewrite an offset
timestamp, the HTTP client does not) is in `PROCESIO-API-NOTES.md`, 2026-11-16 wave section. Action-Execution v3.2.0 also ports Process-Execution's HTTP client verbatim, so a
custom action's REST calls follow the same rules as Call API (the credential-origin rule, headers
reset per request, no `/v1//x` double slash) and an object body is serialized with
`IgnoreDateSetting`, so date-like strings are sent as written. On-prem hosts move on their own
schedule. The 2.1-era behaviour is in the Action-Core v2.2.0 part of the v3.1.0 / v3.2.0 wave section
in `PROCESIO-API-NOTES.md`.

**Upload refuses a bad `CredentialDefaults` (measured on prod 2026-11-30, Web-Api v3.3.0).** Four
packages compiled against the published Action-Core 2.2.0, each wrong in one way, were refused
with HTTP 400, and none was installed (the workspace's custom-action list did not change). The
`target` names the property, and for 272 / 273 also the offending key:

| Code | Package | `value` (after "Class property attributes: FEDecoratorAttribute.CredentialDefaults") | `target` |
|---|---|---|---|
| 270 | defaults on a `Text` property | "is only allowed on a credential component." | `Note` |
| 271 | a nested object as a `properties` value | "is not a JSON object of the expected shape (connectorType, properties) or exceeds 4096 characters." | `Credentials` |
| 272 | a key the REST template does not have | "names a key that is not a field of the credential template." | `Credentials = NotATemplateField.` |
| 273 | `Password` in the defaults | "names a protected (secret) field of the credential template; secrets cannot be defaults." | `Credentials = Password.` |

So upload does check the defaults against the template the property resolves to; the builder's own
validation rule for secret keys only saves the round trip. `procesio customaction-upload` maps all
four codes to a hint.

## What upload refuses (measured on prod, 2026-11)

⚠ **A clean build can be refused at upload.** Upload reads the assembly names the action's own DLL
references, following type forwarders, and answers `214` "Forbidden namespaces" with one entry per
name: "The namespace X is forbidden." for a blacklist prefix, "The namespace X is not allowed." for
a miss on the whitelist. The compiler picks those names, not the `using` lines. The lists are
`WebApi/Application/configs/packages.json`, and three probe uploads matched the Web-Api v3.2.0 copy
name for name.

| Code | Refused assembly |
|---|---|
| `array.Contains(x)`, `text.Split(",").Contains(x)`, `array.SequenceEqual(y)` (C# 14 binds them to `MemoryExtensions`), `.AsSpan()` | `System.Memory` |
| `List<T> x = ["a", "b"];` | `System.Runtime.InteropServices` |
| `lock` on a plain object, `Monitor`, `Interlocked`, `Volatile`, `SemaphoreSlim`, `ManualResetEventSlim`, `ReaderWriterLockSlim`, `ThreadLocal<T>` | `System.Threading` |
| `dynamic` | `Microsoft.CSharp`, `System.Linq.Expressions` |
| `ExpandoObject`, `Expression<...>` | `System.Linq.Expressions` |
| `SmtpClient`, `MailAddress`, `System.Net.Mail.MailMessage` | `System.Net.Mail` |
| `XDocument`, `XElement` | `System.Xml.XDocument` |
| `XPathDocument`, `XmlSerializer` | `System.Xml.XPath`, `System.Xml.XmlSerializer` |
| `DataContractSerializer` | `System.Private.DataContractSerialization`, through a forwarder |
| `ZipArchive`, `GZipStream`, `DeflateStream` | `System.IO.Compression` |
| `ObservableCollection<T>` | `System.ObjectModel` |
| `Dns`, `TcpClient`, `SslStream` | `System.Net.NameResolution`, `System.Net.Sockets`, `System.Net.Security` |
| `ClaimsPrincipal` | `System.Security.Claims` |
| `Process` | `System.Diagnostics.Process` |
| `new UTF8Encoding(false)` (use `Encoding.UTF8` instead, which passes) | `System.Text.Encoding.Extensions` |

- **The replacements** are in the AI Connector Builder's `knowledge/spec-modules/nuget-packages.md`,
  "Code the Upload Refuses". `lock` on a `System.Threading.Lock` field passes, and sending mail
  through `SMTPCredentialsManager.Client.SendEmail` with the SDK's own `MailMessage` passes.
- **Bundled DLLs aren't screened this way.** The check runs only on DLLs that reference Action-Core.
  The bundled Newtonsoft.Json references refused names the upload never reported.
- **Passed in the same uploads:** `File`, `Stream`, `Regex`, `HttpClient`, `XmlDocument`, `SHA256`,
  `HMACSHA256`, `RSA`, `JsonSerializer`, `DataTable`, `ConcurrentDictionary`, `Thread`, `Timer`, LINQ.
  Passed later (2026-12, Action-Core 2.2.0, `net10.0`): `StreamReader`, `MemoryStream`, `CryptoStream`,
  `RijndaelManaged`, `PasswordDeriveBytes`, `Rfc2898DeriveBytes.Pbkdf2`, `RandomNumberGenerator.GetBytes`,
  `SHA256.HashData`, and a `FileModel` both as an input and as an output.

**How to probe this without leaving anything behind.** Upload runs the `.nuspec` check, then this
screening, then decorator validation, and only then the store push. So leave
`ClassDecorator.Description` empty and one property without `[Validator]`, and nothing can reach the
store whatever the screening answers. All the refused names come back in one answer, so one package
can test many references. Reference something blacklisted as a control (`Process.GetCurrentProcess()`):
if it isn't reported, the screening didn't run, because PROCESIO admin uploads skip it. A machine with
only the .NET 8 SDK can still build a faithful package: fetch `Microsoft.NETCore.App.Ref` 10.x and
`Microsoft.Net.Compilers.Toolset` 5.x with `PackageDownload`, compile with its `tasks/net472/csc.exe`
at `/langversion:14`, and zip `lib/net10.0` beside the `.nuspec`. Measured on a package built this way,
not on one built by the .NET 10 SDK.

## Porting .NET Framework crypto code (measured 2026-12)

Desktop code that reads a `CryptoStream` with ONE `Read(buffer, 0, buffer.Length)` call works on
.NET Framework and silently loses the end of the text on .NET 6 and later, where a stream may return
fewer bytes than asked. Seen on 188 of 200 real ciphertexts in one port. Read in a loop until `Read`
returns 0 (or `CopyTo` a `MemoryStream`), then check the port by re-encrypting the decrypted text: it
must give back the stored value byte for byte. `PasswordDeriveBytes` (with its Microsoft-specific
output past 20 bytes) and `RijndaelManaged` still run on `net10.0` and give the same keys as the
desktop, so a port can reuse the original class instead of rewriting the derivation.

One action per package does not force one package per operation: a single action can take an
operation selector as an input and run several related operations behind it, which keeps one package
to version and one credential binding.

## Lifecycle - plan for it, it is unusually rigid

- **A Custom Action cannot be updated in place.** The only route is a new package version
  and a fresh create.
- **It cannot be deleted once used in at least one process.** Deletion is guaranteed only
  while the action has never been placed on a canvas. **Anything that promises to clean up
  after itself must either never drag the action onto a process, or exercise it through the
  action's own test area** (`IsTestable = true` opens one), or the cleanup fails by design.
- **Measured (2026-10): the API does not enforce that rule.** `DELETE /api/actions/{id}` answered
  200 for an action used in a saved process, and the process still ran it afterwards (its
  package stays in the store). The designer's own Delete was not tried on a used action. So the
  rule is docs-only today; do not rely on it either way, and never delete an action a live
  process may still run.
- **The store keeps a package id + version for good** (details below): to re-upload after a
  delete, keep the exact `.nupkg` file, because a rebuild of the same version is refused.

## The dependency whitelist - two lists, and the second is the sharp one

"Other libraries that are not offered by Microsoft need to be whitelisted with us." The
docs publish both lists as a JSON configuration block. **This section reads the public docs, whose
lists are an older subset.** What prod enforces is in "What upload refuses" above: `System.Net.Http`,
`System.Security.Cryptography` and `System.Text.Json`, for example, do pass.

**Packages:** `Ringhel.Procesio.Action.Core`, `Newtonsoft.Json`, `JetBrains.Annotations`,
`SimMetrics.Net`, `CsvHelper`, `DocumentFormat`, `DocumentFormat.OpenXml`,
`DocumentFormat.OpenXml.Packaging`, `DocumentFormat.OpenXml.Spreadsheet`, `Ical.Net`.

**Namespaces:** the packages above plus `System.Runtime`, `System.Linq`,
`System.Threading.Tasks`, `System.Collections`, `System.Private.CoreLib`,
`System.Private.Uri`, `corlib`, `System.Text.RegularExpression`,
`System.Diagnostics.Debug`, `System.ComponentModel`, `System.Data`, `System.Console`,
and five `System.Net.*` entries.

Four things fall out, and they decide designs:

1. **The package list allows OpenXml; the namespace list only names `.Packaging` and
   `.Spreadsheet`.** `DocumentFormat.OpenXml.Wordprocessing` (a DOCX body) and
   `DocumentFormat.OpenXml.Presentation` (a PPTX) are **absent**. So the documented
   capability is **XLSX-shaped**, and the common assumption that one library buys three
   formats does not survive the namespace list. Untested; treat DOCX and PPTX in C# as
   unproven until someone runs it.
2. **`System.IO` is absent** while the core assemblies are present. The file example in
   the same docs uses a `Stream`. Read that as **streams yes, file system unstated** - 
   and do not design against a temp path without measuring first.
3. **Also absent**: `System.Net.Http`, `System.Security.Cryptography`, `System.Text.Json`,
   `System.IO.Compression`. No PDF library of any kind appears, so **PDF inside a Custom
   Action is a vendor request**, while PDF text extraction is available with no gate at all
   through the native action and the Python action.
4. **The published list contains two misspellings**, `WhitelistNamesapaces` and
   `System.Text.RegularExpression` in the singular. If namespaces are matched literally,
   `System.Text.RegularExpressions` is not whitelisted. A typo inside an allowlist is
   load-bearing; verify before relying on regex.

The whitelist is published **as a configuration block**, which is a deployment-owned
artefact. Whether a self-hosted operator can edit it, and therefore whether the dependency
constraint is topology-dependent, **is not documented**. Ask before promising a customer a
library that is not on the list.

## How a file reaches a Custom Action - a stream, never a path

```csharp
IEnumerable<FileModel> FileList { get; set; }   // or a single FileModel

foreach (var file in FileList)
{
    _ = file.Name;              // string
    _ = file.File;              // Stream — the content
}
```

`FileModel` has exactly two properties, `Name` and `File`. The front end binds it with
`[FEDecorator(Type = FeComponentType.File)]` against a file-typed process variable.
**Nothing in the documentation states that a Custom Action has a file system**, in either
direction, and nothing states whether anything written during one invocation survives into
the next. Both are open questions, and the second one is the expensive one: a per-run
filesystem and no filesystem look identical in the docs and behave very differently across
an async split.

## The scripting actions, for comparison

Four exist, and they are not one sandbox with four languages.

| Action | Libraries | File position |
|---|---|---|
| **Javascript** | none ("no access to specific libraries") | - |
| **Node** | a fixed list of **24**, no additions | docs state plainly it "does not support working with files" |
| **Python** | 9 preinstalled, including **pdfplumber**, **PyPDF2**, **pandas**, **spacy**, **pillow** | "Files cannot be added in Python script", then the base64 bridge below |
| **Ruby** | 9 gems, none document-related | - |

**The platform's documented file channel for a script is base64 through process
variables**, not a file system: `File to BASE64` turns a File variable into a string, the
script works on the string, and `Base64 to File` turns the result back into a File. Use
that bridge rather than looking for a path.

## Before building a Custom Action, check the catalogue

A large amount of file work needs no custom code, no upload and no whitelisting request:

- **PDF**: Extract Text (returns concatenated text **plus** per-word JSON with position and
  font), Extract Embedded Files, Area Mapper, Merge Files, Select/Remove pages,
  Acroform Insert Image.
- **Excel**: Create Workbook, Split Workbook, XLS To XLSX, Insert/Rename/Delete Sheet,
  Get Sheet Names, Read Range, Read Range from CSV, Copy Paste, Apply Formula,
  Get Named Range, Get Last Used Row.
- **Documents**: Generate Document (from a Document Designer template), HTML to PDF,
  DOCX to PDF, DOCX to HTML, Word Mail Merge, Export to CSV/XLSX, Write (list) to file,
  Read file, File to Base64, plus an Archive sub-folder for compress and decompress.

**Rule of thumb: catalogue action first, then Python action, then Node, then a Custom
Action.** The order tracks cost - the first three need no upload, no versioning ritual, no
GitHub PAT and no vendor whitelisting request, and only the Custom Action carries a
lifecycle you cannot undo.

## Documented size limits - and which ones do not apply

| Limit | Applies to |
|---|---|
| 100 MB | FTP/sFTP **Download File** |
| 1 GB | FTP/sFTP **Upload File** |
| 500 MB (default `maxfilesize`) | form **File Upload** element, and files that come from outside the platform (email attachments, SFTP downloads) |
| 1024 MB (`fileStorageConfig:MaxGeneratedFileSize`) | the OUTPUT file of a built-in action (Export To XLSX / CSV, Execute Query to File, Generate Document and the like), since Process-Execution v3.3.0 (read in source) |

Before Process-Execution v3.3.0 an action's output file was compared with the 500 MB `MaxFileSize`; now it is
compared with `MaxGeneratedFileSize` (1024 MB, overridable by the deployment through
`PROCESS_EXECUTION_fileStorageConfig__MaxGeneratedFileSize`), and `MaxFileSize` applies only to files from outside the
platform. The check covers buffered and streamed outputs; a streamed file is cut while it flows and the action fails with
`File size exceeds the allowed limit for file <name>.` A streamed file is never deduplicated by hash.

**None of these is documented to bind a Custom Action.** No size limit, timeout, memory limit or
concurrency statement is documented for Custom Actions at all, and whether the custom-action path
(Action-Execution) has its own output-file check was not read. Measure before quoting a figure to anyone.

## Measured live (2026-10, Action-Core 2.1.0, `net10.0`, prod)

Each point below was run, not read: packages built with the .NET 10 SDK, uploaded with
`procesio customaction-upload`, exercised with the side-panel Test, `customaction-test` and a
process run.

**Upload and the package store**
- **One package per id + version, kept even after every action using it is deleted.** The same
  bytes upload again fine (a second action from the same file, or a re-upload after a delete).
  A *different* build under an id + version the store already has is refused with `207` "Failed
  to upload Action Template package to repository." A rebuild of an unchanged project counts as
  different (the `.nupkg` carries timestamps), so either keep the exact file or bump the version.
  The scope (per workspace or global) was not measured.
- **A package refused by validation does not take the version.** After a `259` refusal, a fixed
  build under the same version uploaded fine. (The older "a failed upload burns the version"
  applies to failures after the push, such as the `207` above.)
- Validation codes seen: `259` "FEDecoratorAttribute.DefaultValue value is not of the same type of
  the current property." (target = the property): `DefaultValue` is an `object`, so an `int`
  property needs `DefaultValue = 4`, not `"4"`. `202` "The .nupkg file contains more than 1
  action." `213` "Forbidden assemblies." with target "Assembly reference is not allowed: <name>"
  for a package outside the whitelist.
- **A property of a user-defined class type is NOT refused at upload**, although the docs say
  such types are not accepted. Run-time behaviour was not tested; keep to the documented types.
- **`CanAddFromToolbar = false`** uploads fine and the action is then missing from the designer's
  Custom Actions list.
- **The documented `.csproj` template warns `NU5118`** on every build (the action's own dll is
  added twice: once by the SDK, once by `IncludeDepsInPackage`). Harmless. `<BuildOutputInPackage
  Include="$(OutDir)*" Exclude="$(OutDir)$(TargetFileName)" />` removes the warning.

**In the designer**
- The display name and icon come from the Create custom action panel (sent as headers), never
  from the package; the canvas node and the properties title show that name.
- The Create custom action panel has no `<input type=file>` in the DOM: "Choose file" creates one
  on click. A scripted browser hands it a file by patching `HTMLInputElement.prototype.click`
  once (assign a `DataTransfer` FileList, fire `input` and `change`); the panel then shows the file.
- `IEnumerable<string>` with `FeComponentType.DataType` binds to a `list<String>` variable, both as
  input and output; Test Action shows the output as a JSON array.
- `DependencyDecorator` with `Operator.Equals` on a Select hides and shows the dependent field
  live in the properties panel as the Select changes.
- `FeComponentType.Credentials_Rest` renders a credential picker listing the workspace's REST API
  credentials plus "Create credential". `Credential.Client.GetAsync("/relative/path", new(), new())`
  is sent to the credential's URL: keep the base address in the credential, only paths in code.
- `customaction-test` drives an action with a credential input by binding the credential's
  instance id directly: a variable for it has no data type, and the API answers that with a 400.

**The palette folders that hold non-core actions** (Platform Actions): `Community-Made`
(community actions: time zone and temperature converters, list statistics), `Beta` (actions
still being tested; it can be empty), and `To be decommissioned` (older versions such as
Call API v1/v2/v3, Execute Query V1/V2 and Python (Old), kept for the processes that use them).


## A declared Azure Storage credential arrives as null (v3.1.0, 2026-11-02)

Action-Execution has no credential builder for `AZURE_STORAGE` (the root `Azure Storage Account`
template). A custom action that declares one through `Credentials_Custom` by template GUID gets
null at run time, with no error and no log line (documented by the platform as a known gap). Only
the built-in Azure Storage connector, which runs in Process-Execution, reads that credential. In a
custom action, take the account name and key through a custom or REST credential instead.
