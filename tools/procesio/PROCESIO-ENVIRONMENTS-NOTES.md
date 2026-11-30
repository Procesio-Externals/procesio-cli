# PROCESIO environments - model & mechanics

PROCESIO ships as independent installations with no data path between them (each has
its own hosts, its own accounts). This tool models each installation as a named
**environment** `<Client>-<ENV>` carrying the four hosts it lives on, and binds each
credential to one environment.

## The four hosts

| field        | what it is                              | prod value                 |
|--------------|------------------------------------------|----------------------------|
| `web_base`   | Web API - every REST call                | `https://webapi.procesio.app` |
| `app_base`   | designer / front-end - designer URLs + the login CORS `Origin`/`Referer` | `https://procesio.app` |
| `forms_base` | public forms host - rendered-form URLs   | `https://forms.procesio.app` |
| `auth_base`  | legacy Proxy/Authentication host (login actually goes to `web_base`; rarely used) | `https://auth.procesio.app` |

The `-qa` / `-dev` installations follow a host family: `webapi-qa.` / `qa.` /
`forms-qa.` and `webapi-dev.` / `dev.` / `forms-dev.`.

## Two layers, merged at read time

- **Built-in presets** in `environments.py::BUILTIN` (`Main-PROD/QA/DEV`) - PROCESIO's
  own infra, framework-shared, available with zero setup. These are *framework* data
  (public app hostnames), like the historical hard-coded defaults were.
- **User registry** at `context-state-knowledge/config/procesio/environments.json`
  (per-user, wipeable) - client-specific environments (`Acme-*`, …) and the
  `default` pointer. A user entry with a built-in's name **overrides** it (correct a
  moved Internal host without a code change). Client installation URLs are
  customer-specific, so they are **user data** and live here, never in shared code.

## Resolution precedence (both credential + URL)

Active **environment** for a call, highest first:
1. `--environment <name>` flag,
2. the credential's own `environment` binding,
3. the stored `default` environment,
4. `Main-PROD`.

The resolved environment's URLs are folded into the profile the client holds, so
`config.web_base/app_base/forms_base/auth_base` pick them up. An explicit per-profile
URL override (a rare `web_base` on the credential blob itself) still wins - injection
uses `setdefault`.

Active **credential** for a call: `--profile` → the credential bound to the active
environment → the stored default profile. So switching environment also switches which
account/key is used, provided exactly one credential is bound there.

## Backward compatibility (why nothing breaks on upgrade)

A pre-existing single-credential setup keeps working as production with **nothing to
re-enter**: no registry file + an **unbound** credential ⇒ `Main-PROD` ⇒ the exact
historical hard-coded URLs. Existing credentials carry no `environment` field, so they
resolve to `Main-PROD` automatically.

## Operating it

```
list-environments                       # what exists, which is default, bound creds
add-environment --name Acme-PROD \     # register a client installation
    --web-base https://webapi.acme… --app-base https://acme… --forms-base https://forms.acme…
set-environment --name Main-QA       # move the default pointer (persists)
add-credential --name qa-me --type userpass --username … --environment Main-QA
<any action> --environment Main-DEV  # one call against another env, default unchanged
```

`add-environment` needs all three of `--web-base/--app-base/--forms-base`; `client`/`env`
are derived from the `<Client>-<ENV>` name when omitted. Built-in `Internal-*` cannot be
removed. Names are matched case-insensitively.

## The form-code-key is per environment too

A form's "Switch to code" CSS and JavaScript (`Data.code`) is AES-encrypted with a key
the installation's web app holds. The platform team confirmed it is one key per
INSTALLATION: the same on every workspace of it, not guaranteed to match on another. So
the tool resolves it from the call's environment like everything else here
(`form_code_keys.py`).

The key is public, not a credential. The web app does the AES step in the browser, so the
value is a string literal in the JavaScript it serves before sign-in (`app.<hash>.js`, the
string passed to CryptoJS `encrypt` next to `PASSWORD_KEY`). PROCESIO's own installations
share one value, read from the Main-PROD, Main-QA and Main-DEV web apps on 2026-11-25 and
versioned in `form_code_keys.PUBLIC`, so nobody has to store it. Lookup, first hit wins:

- `form-code-key@<env>` when stored, an explicit override;
- for the DEFAULT environment only, the bare legacy `form-code-key`. It stays ahead of the
  published value because the web platform hands an on-premise installation's key this way
  (below);
- the installation's published value: `PUBLIC` for Main-*, or a `form_code_key` field on a
  client installation's entry in `environments.json`;
- else an error saying where to read the value. Never another environment's key: a blob
  encrypted with the wrong installation's key is one its renderer cannot open, and the
  form goes blank.

```
python scripts/set-credential.py procesio form-code-key@Acme-PROD
```

In a turn of the platform's assistant nobody can store a credential. There the key comes
from the deployment, as the bare `form-code-key`: see "A secret that belongs to the
installation" in `webplatform/aat_mcp/AAT-MCP-NOTES.md`. A deployment on PROCESIO's own
installations can leave it unset now; an on-premise one sets it to that installation's
value.

## Tests / isolation

The suite's autouse `_isolate_userdata` fixture (conftest) pins `AAT_USERDATA_DIR` to a
temp dir, so every test starts from the built-ins with `default = Main-PROD` and no
test reads or writes the developer's real registry. Userpass login tests must also take
the `store` fixture (in-memory creds) or a persistent cached token skips the login.

## Optional modules differ per environment (`procesio features`)

Since Web-Api v3.1.0 (2026-11-02) an installation can switch Forms, Data Store and Execution
Environment off, and custom actions are on only where a NuGet store is configured.
`procesio features` (GET /api/Features) answers which are on for the environment a call
targets. A switched-off module answers its endpoints with 400 code 1013 ("This feature is
disabled on this environment."), which the tool reports as `feature_disabled`; saving a process
that uses Data Store, Query Store or Form Trigger actions is refused there, and import skips
such flows. Check `procesio features --environment <Client>-<ENV>` before building forms or data
stores for an on-prem or client installation. Detail: PROCESIO-API-NOTES.md, the v3.1.0 / v3.2.0
wave.
