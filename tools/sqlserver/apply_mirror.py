"""Apply a schema mirror (the folder written by `schema-extract` / extract.py) to a target DB.

Engine half of the `schema-apply` action. Pure planning (file discovery, ordering,
batch splitting) is separate from execution so both are testable with a fake
connection.

Mirror layout understood (one .sql file per object, GO-separated batches)::

    Schemas/<schema>.sql
    Tables/<schema>.<table>.sql                CREATE TABLE batch, then FK / index batches
    Functions/**/<schema>.<name>.sql           (Scalar/, TableValued/, Inline/ ... any depth)
    Views/<schema>.<name>.sql
    StoredProcedures/<schema>.<name>.sql       (Procedures/ is accepted as an alias)
    Triggers/<schema>.<name>.sql               table (DML) triggers
    DatabaseTriggers/<name>.sql                database-scope DDL triggers

Order of execution: schemas, CREATE TABLE of every table, the remaining table
batches (foreign keys, indexes), functions, views, procedures, table triggers,
database triggers. Objects that fail (typically a missing dependency) are retried
in further passes while at least one object succeeds, resuming at the batch that
failed so a multi-batch file never re-runs batches that already succeeded.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tools._lib import dbquery, dbschema

# (phase key, public type label) in execution order.
PHASES = (
    ("schemas", "schema"),
    ("tables", "table"),
    ("table_extras", "table_extra"),
    ("functions", "function"),
    ("views", "view"),
    ("procedures", "procedure"),
    ("triggers", "trigger"),
    ("database_triggers", "database_trigger"),
)
TYPE_OF_PHASE = dict(PHASES)

_CREATE_TABLE_RE = re.compile(r"^\s*CREATE\s+TABLE\b", re.IGNORECASE | re.MULTILINE)
MAX_RETRY_PASSES = 5
ERROR_CHARS = 600

_EXISTING_SQL = """
SELECT 'O' AS kind, SCHEMA_NAME(schema_id) AS sch, name AS nm FROM sys.objects WHERE is_ms_shipped = 0
UNION ALL SELECT 'S', name, name FROM sys.schemas
UNION ALL SELECT 'T', NULL, name FROM sys.triggers WHERE parent_class = 0
"""


class Item:
    """One executable unit: an object (or the extras of a table) with its batches."""

    def __init__(self, phase: str, schema: str, name: str, file: Path, batches: list[str]):
        self.phase = phase
        self.type = TYPE_OF_PHASE[phase]
        self.schema = schema
        self.name = name
        self.file = file
        self.batches = batches
        self.next_batch = 0
        self.error: str | None = None
        self.skipped = False
        self.exists = False

    @property
    def qname(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name

    @property
    def done(self) -> bool:
        return self.skipped or self.next_batch >= len(self.batches)


def _read_batches(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    # Same normalization as `query`: consistent CRLF so stored module text is clean.
    return dbschema.split_go_batches(dbquery.normalize_eol(text))


def _split_name(path: Path) -> tuple[str, str]:
    stem = path.stem
    if "." in stem:
        schema, _, name = stem.partition(".")
        return schema, name
    return "", stem


def _files(root: Path, *dirs: str) -> list[Path]:
    out: list[Path] = []
    for d in dirs:
        base = root / d
        if base.is_dir():
            out.extend(p for p in base.rglob("*.sql") if p.is_file())
    return sorted(out, key=lambda p: (str(p.parent).lower(), p.name.lower()))


def parse_schema_filter(raw: str | None) -> set[str] | None:
    if not raw or raw.strip().lower() in ("", "all", "*"):
        return None
    return {s.strip().lower() for s in raw.split(",") if s.strip()}


def build_plan(mirror_dir: str | Path, schemas: set[str] | None = None) -> list[Item]:
    """Discover and order every item of the mirror, honouring the schema filter.

    Database-scope triggers have no schema; they are included whenever the schema
    filter is absent or selects `dbo` (they write to dbo audit tables).
    """
    root = Path(mirror_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"mirror directory not found: {root}")

    def wanted(schema: str) -> bool:
        return schemas is None or schema.lower() in schemas

    items: list[Item] = []
    for p in _files(root, "Schemas"):
        schema, name = _split_name(p)
        sname = name or schema
        if wanted(sname):
            items.append(Item("schemas", "", sname, p, _read_batches(p)))

    extras: list[Item] = []
    for p in _files(root, "Tables"):
        schema, name = _split_name(p)
        if not wanted(schema):
            continue
        batches = _read_batches(p)
        create = [b for b in batches if _CREATE_TABLE_RE.search(b)]
        rest = [b for b in batches if not _CREATE_TABLE_RE.search(b)]
        items.append(Item("tables", schema, name, p, create))
        if rest:
            extras.append(Item("table_extras", schema, name, p, rest))
    items.extend(extras)

    for phase, dirs in (
        ("functions", ("Functions",)),
        ("views", ("Views",)),
        ("procedures", ("StoredProcedures", "Procedures")),
        ("triggers", ("Triggers",)),
    ):
        for p in _files(root, *dirs):
            schema, name = _split_name(p)
            if wanted(schema):
                items.append(Item(phase, schema, name, p, _read_batches(p)))

    if schemas is None or "dbo" in schemas:
        for p in _files(root, "DatabaseTriggers"):
            items.append(Item("database_triggers", "", p.stem, p, _read_batches(p)))

    order = {phase: i for i, (phase, _t) in enumerate(PHASES)}
    items.sort(key=lambda it: order[it.phase])  # stable: keeps the within-phase file order
    return items


def existing_objects(conn) -> set[tuple[str, str]]:
    """Lower-cased (schema, name) of what already exists; schemas as (name, name);
    database triggers as ("", name)."""
    cur = conn.cursor()
    cur.execute(_EXISTING_SQL)
    found: set[tuple[str, str]] = set()
    for kind, sch, nm in cur.fetchall():
        if kind == "T":
            found.add(("", str(nm).lower()))
        else:
            found.add((str(sch).lower(), str(nm).lower()))
    return found


def mark_existing(items: list[Item], existing: set[tuple[str, str]]) -> None:
    table_exists: dict[tuple[str, str], bool] = {}
    for it in items:
        key = (it.schema.lower(), it.name.lower())
        if it.phase == "schemas":
            it.exists = (it.name.lower(), it.name.lower()) in existing
        elif it.phase == "database_triggers":
            it.exists = ("", it.name.lower()) in existing
        else:
            it.exists = key in existing
        if it.phase == "tables":
            table_exists[key] = it.exists
    for it in items:
        if it.phase == "table_extras":
            it.exists = table_exists.get((it.schema.lower(), it.name.lower()), False)


def _run_item(cur, item: Item) -> bool:
    """Run the remaining batches; True when the item is complete."""
    while item.next_batch < len(item.batches):
        try:
            cur.execute(item.batches[item.next_batch])
        except Exception as exc:  # noqa: BLE001 - driver errors differ; text is the signal
            item.error = " ".join(str(exc).split())[:ERROR_CHARS]
            return False
        item.next_batch += 1
    item.error = None
    return True


def execute_plan(conn, items: list[Item], *, skip_existing: bool,
                 max_passes: int = MAX_RETRY_PASSES) -> dict[str, Any]:
    """Run the plan. Returns per-type counts, failures and the pass count."""
    cur = conn.cursor()
    pending: list[Item] = []
    for it in items:
        # A schema that already exists can never be created again: always skip it.
        if it.exists and (skip_existing or it.phase == "schemas"):
            it.skipped = True
            continue
        if not _run_item(cur, it):
            pending.append(it)

    passes = 0
    while pending and passes < max_passes:
        passes += 1
        still: list[Item] = []
        for it in pending:
            if not _run_item(cur, it):
                still.append(it)
        progress = len(still) < len(pending)
        pending = still
        if not progress:
            break

    counts = {label: {"planned": 0, "applied": 0, "skipped_existing": 0, "failed": 0}
              for _p, label in PHASES}
    for it in items:
        c = counts[it.type]
        c["planned"] += 1
        if it.skipped:
            c["skipped_existing"] += 1
        elif it.done:
            c["applied"] += 1
        else:
            c["failed"] += 1
    failures = [
        {"type": it.type, "object": it.qname, "file": it.file.name, "error": it.error}
        for it in pending
    ]
    return {"counts": counts, "failures": failures, "retry_passes": passes}


def plan_view(items: list[Item]) -> list[dict[str, Any]]:
    return [
        {"order": i + 1, "type": it.type, "object": it.qname, "file": it.file.name,
         "batches": len(it.batches), "exists": it.exists}
        for i, it in enumerate(items)
    ]
