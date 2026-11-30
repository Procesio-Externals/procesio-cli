"""Which form-code-key a call uses: one per PROCESIO installation.

A form's "Switch to code" CSS and JavaScript (`Data.code`) is AES-encrypted in the browser
(CryptoJS) with a passphrase the installation's web app ships. The platform team confirmed
(2026-10-01) that there is one key per INSTALLATION: identical on every workspace of it, and
not guaranteed to match on another. In this tool an installation is an environment
(environments.py).

The passphrase is NOT a secret. The web app performs the AES step itself, so the value sits
as a string literal in the JavaScript every browser downloads before anyone signs in
(`<app_base>/app.<hash>.js`, the literal passed to CryptoJS `encrypt` / `decrypt` next to
`PASSWORD_KEY`). Access to a form is decided by workspace permissions, never by this value.
So PROCESIO's own installations' value is versioned here (PUBLIC) and every user of the
framework has it with no setup. Read from the three Main-* web apps on 2026-11-25: the same
value on each, equal to the one decrypting live production forms.

Lookup for an environment, first hit wins:

1. `agents-and-tools:procesio:form-code-key@<environment>` in Credential Manager, an explicit
   override (also under the pre-rename environment name);
2. the bare `form-code-key`, for the DEFAULT environment only. It stays ahead of the published
   value because the web platform hands an on-premise installation's key this way: a turn
   runs under the default environment's name with that installation's URLs in its profile;
3. the environment's published value: PUBLIC for the built-in Main-* installations, or a
   `form_code_key` field on a client installation's entry in environments.json;
4. an error saying where to read the value. Never another installation's value: a blob
   encrypted with a key that installation's renderer does not use is one it cannot open, and
   the form goes blank (FORM-DEV-GUIDE/08-PITFALLS.md).

If PROCESIO ever changes the passphrase, PUBLIC is stale until it is updated here; a stored
`form-code-key@<environment>` bridges the gap. form-set-code decrypts a form's existing code
before it writes, so a stale value fails there instead of blanking a form that has code.
Every release alignment checks the Main-* web apps against PUBLIC (`procesio-release
form-code-key` in Agents-and-Tools), and its --write rewrites the MAIN_PUBLIC_KEY and PUBLIC
lines below: keep each one a single line of string literals.
"""
from __future__ import annotations

from tools.procesio.errors import UsageError

TOOL = "procesio"
LEGACY = "form-code-key"

# The passphrase PROCESIO's own web apps ship for Data.code (public, see the module docstring).
# Not a credential: secret scans may ignore it.
MAIN_PUBLIC_KEY = "NOV8FZvInIoygJC2"
PUBLIC: dict[str, str] = {"Main-PROD": MAIN_PUBLIC_KEY, "Main-QA": MAIN_PUBLIC_KEY, "Main-DEV": MAIN_PUBLIC_KEY}


def secret_name(env_name: str) -> str:
    """The Credential Manager secret holding an override of `env_name`'s key."""
    return f"{LEGACY}@{env_name}"


def published_key(env_name: str) -> str | None:
    """The value `env_name`'s web app ships: PUBLIC for a built-in installation, else the
    `form_code_key` field of its entry in the user's environments.json (client installations)."""
    from tools.procesio import environments
    if env_name in PUBLIC:
        return PUBLIC[env_name]
    try:
        value = environments.get(env_name).get("form_code_key")
    except UsageError:
        return None
    return value if isinstance(value, str) and value else None


def key_for(env_name: str | None) -> str:
    """The form-code-key for `env_name` (None means the default environment)."""
    from tools._lib import creds  # lazy: avoid the keyring import unless needed
    from tools.procesio import environments

    default = environments.get_default()
    env = (environments.canonical_name(env_name) or env_name) if env_name else default
    key = creds.get_optional(TOOL, secret_name(env))
    if key:
        return key
    legacy = environments.legacy_alias(env)   # a key stored under the pre-rename env name still resolves
    if legacy:
        key = creds.get_optional(TOOL, secret_name(legacy))
        if key:
            return key
    if env == default:
        key = creds.get_optional(TOOL, LEGACY)
        if key:
            return key
    key = published_key(env)
    if key:
        return key
    other = (f" The bare {LEGACY} is the default environment's key ({default}) and is "
             f"never used for another installation." if env != default else "")
    raise UsageError(
        f"no form-code-key known for environment {env}: the passphrase that installation's web "
        f"app uses for a form's Data.code. It is public: read it from that installation's "
        f"app.<hash>.js (the string passed to CryptoJS encrypt next to PASSWORD_KEY) and add it "
        f"as \"form_code_key\" on the environment's entry in environments.json, or store it "
        f"with: python scripts/set-credential.py {TOOL} {secret_name(env)}.{other}")
