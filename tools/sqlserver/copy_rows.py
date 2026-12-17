"""Row copy between two SQL Server profiles - engine half of the `copy-rows` action.

The source is only ever read (SELECT under READ UNCOMMITTED). The target is
written with batched parameterised INSERTs. Identifiers are validated and
bracket-quoted; the operator-provided --where / --order-by text is checked with
the shared read-only guard (no write keywords, no second statement) because it
runs on the source.

Column handling: computed columns and rowversion/timestamp columns are skipped
(the engine generates them), IDENTITY values are preserved with IDENTITY_INSERT,
columns named in --mask are overwritten with a literal, and a column that exists
only on the target is left to its default / NULL.
"""
from __future__ import annotations

import re
import time
from typing import Any, Iterable

from tools._lib import dbquery

_IDENT_RE = re.compile(r"^[A-Za-z0-9_$#@ ]+$")
SKIP_TYPES = {"timestamp", "rowversion"}
UNSUPPORTED_TYPES = {"sql_variant", "hierarchyid", "geography", "geometry"}
DEFAULT_BATCH = 1000
LOB_BATCH = 100

_COLUMNS_SQL = """
SELECT c.name AS name, t.name AS type_name, c.is_identity AS is_identity,
       c.is_computed AS is_computed, c.max_length AS max_length
FROM sys.columns c
JOIN sys.types t ON t.user_type_id = c.user_type_id
WHERE c.object_id = OBJECT_ID(?)
ORDER BY c.column_id
"""


class CopyError(Exception):
    """Invalid copy request or a failure while copying. -> invalid_argument / error."""


def quote_ident(part: str) -> str:
    if not part or not _IDENT_RE.match(part):
        raise CopyError(f"invalid identifier: {part!r}")
    return "[" + part.replace("]", "]]") + "]"


def quote_col(name: str) -> str:
    """Column names come from the catalog (trusted), so any character is escaped, not refused."""
    return "[" + name.replace("]", "]]") + "]"


def parse_table(table: str) -> tuple[str, str]:
    schema, sep, name = table.partition(".")
    if not sep:
        schema, name = "dbo", table
    return schema, name


def qualified(table: str) -> str:
    schema, name = parse_table(table)
    return f"{quote_ident(schema)}.{quote_ident(name)}"


def parse_masks(raw: Iterable[str] | None) -> dict[str, Any]:
    """['Pass=test', 'UserServer=NULL'] -> {'Pass': 'test', 'UserServer': None}.

    NULL (any case, unquoted) means SQL NULL; everything else is the literal text.
    A single pair of surrounding single quotes is removed, so 'NULL' in quotes
    stays the string NULL and '' is the empty string.
    """
    masks: dict[str, Any] = {}
    for item in raw or []:
        col, sep, val = item.partition("=")
        col = col.strip()
        if not sep or not col:
            raise CopyError(f"--mask must be col=literal, got {item!r}")
        if val.upper() == "NULL":
            masks[col] = None
        elif len(val) >= 2 and val[0] == "'" and val[-1] == "'":
            masks[col] = val[1:-1]
        else:
            masks[col] = val
    return masks


def _check_predicate(where: str | None, order_by: str | None) -> None:
    probe = "SELECT 1 FROM t"
    if where:
        probe += f" WHERE {where}"
    if order_by:
        probe += f" ORDER BY {order_by}"
    try:
        dbquery.assert_read_only(probe)
    except dbquery.WriteGuardError as e:
        raise CopyError(f"--where/--order-by rejected by the read-only guard: {e}") from e


def build_select(table: str, columns: list[str], where: str | None,
                 order_by: str | None, top: int | None) -> str:
    cols = ", ".join(quote_col(c) for c in columns)
    top_sql = f"TOP ({int(top)}) " if top else ""
    sql = f"SELECT {top_sql}{cols} FROM {qualified(table)} WITH (NOLOCK)"
    if where:
        sql += f" WHERE {where}"
    if order_by:
        sql += f" ORDER BY {order_by}"
    return sql


def build_count(table: str, where: str | None, order_by: str | None, top: int | None) -> str:
    inner = f"SELECT {f'TOP ({int(top)}) ' if top else ''}1 AS x FROM {qualified(table)} WITH (NOLOCK)"
    if where:
        inner += f" WHERE {where}"
    if top and order_by:
        inner += f" ORDER BY {order_by}"
    return f"SELECT COUNT(*) FROM ({inner}) q"


def table_columns(conn, table: str) -> list[dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(_COLUMNS_SQL, [qualified(table)])
    cols = [c[0] for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    if not rows:
        raise CopyError(f"table not found (or no columns): {table}")
    return rows


def _scalar(conn, sql: str, params: list | None = None) -> Any:
    cur = conn.cursor()
    cur.execute(sql, params) if params else cur.execute(sql)
    row = cur.fetchone()
    return row[0] if row else None


def plan_columns(source_cols: list[dict], target_cols: list[dict],
                 masks: dict[str, Any]) -> dict[str, Any]:
    src = {c["name"].lower(): c for c in source_cols}
    copied: list[dict] = []
    skipped: list[dict] = []
    missing_in_source: list[str] = []
    for c in target_cols:
        name = c["name"]
        if c.get("is_computed"):
            skipped.append({"name": name, "reason": "computed"})
        elif str(c["type_name"]).lower() in SKIP_TYPES:
            skipped.append({"name": name, "reason": "rowversion"})
        elif str(c["type_name"]).lower() in UNSUPPORTED_TYPES:
            skipped.append({"name": name, "reason": f"unsupported type {c['type_name']}"})
        elif name.lower() not in src:
            missing_in_source.append(name)
        else:
            copied.append(c)
    names = {c["name"].lower() for c in copied}
    for col in masks:
        if col.lower() not in names:
            raise CopyError(f"--mask column {col!r} is not a copied column of the table")
    return {"copied": copied, "skipped": skipped, "missing_in_source": missing_in_source}


def _has_lob(cols: list[dict]) -> bool:
    return any(int(c.get("max_length") or 0) == -1
               or str(c["type_name"]).lower() in ("text", "ntext", "image", "xml")
               for c in cols)


def copy_table(src_conn, dst_conn, *, table: str, where: str | None, order_by: str | None,
               top: int | None, masks: dict[str, Any], nocheck_constraints: bool,
               disable_triggers: bool, batch_size: int | None, write: bool,
               allow_nonempty: bool) -> dict[str, Any]:
    _check_predicate(where, order_by)
    tbl = qualified(table)
    source_cols = table_columns(src_conn, table)
    target_cols = table_columns(dst_conn, table)
    plan = plan_columns(source_cols, target_cols, masks)
    copied = plan["copied"]
    if not copied:
        raise CopyError(f"no copyable columns for {table}")
    names = [c["name"] for c in copied]
    mask_idx = {}
    lower_to_idx = {n.lower(): i for i, n in enumerate(names)}
    for col, val in masks.items():
        mask_idx[lower_to_idx[col.lower()]] = val
    has_identity = any(c.get("is_identity") for c in copied)
    lob = _has_lob(copied)

    src_cur = src_conn.cursor()
    src_cur.execute("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    source_rows = int(_scalar(src_conn, build_count(table, where, order_by, top)) or 0)
    target_before = int(_scalar(dst_conn, f"SELECT COUNT(*) FROM {tbl}") or 0)

    result: dict[str, Any] = {
        "table": table,
        "source_rows": source_rows,
        "target_rows_before": target_before,
        "columns": {
            "copied": names,
            "masked": sorted(masks),
            "skipped": plan["skipped"],
            "missing_in_source": plan["missing_in_source"],
            "identity": has_identity,
            "lob": lob,
        },
        "write": bool(write),
        "inserted": 0,
    }
    if not write:
        return result
    if target_before and not allow_nonempty:
        raise CopyError(
            f"target table {table} already holds {target_before} rows; pass --allow-nonempty "
            "to append, or empty it first")

    size = int(batch_size) if batch_size else (LOB_BATCH if lob else DEFAULT_BATCH)
    insert_sql = (f"INSERT INTO {tbl} (" + ", ".join(quote_col(n) for n in names)
                  + ") VALUES (" + ", ".join("?" for _ in names) + ")")
    select_sql = build_select(table, names, where, order_by, top)

    cur = dst_conn.cursor()
    started = time.monotonic()
    disabled_checks = disabled_triggers = identity_on = False
    inserted = 0
    try:
        if nocheck_constraints:
            cur.execute(f"ALTER TABLE {tbl} NOCHECK CONSTRAINT ALL")
            disabled_checks = True
        if disable_triggers:
            cur.execute(f"DISABLE TRIGGER ALL ON {tbl}")
            disabled_triggers = True
        if has_identity:
            cur.execute(f"SET IDENTITY_INSERT {tbl} ON")
            identity_on = True
        # Large (max) columns make fast_executemany allocate by the biggest value and
        # have been unreliable; those tables use plain executemany in smaller batches.
        try:
            cur.fast_executemany = not lob
        except Exception:  # noqa: BLE001 - fakes / old drivers
            pass
        reader = src_conn.cursor()
        reader.execute(select_sql)
        while True:
            chunk = reader.fetchmany(size)
            if not chunk:
                break
            rows = []
            for r in chunk:
                row = list(r)
                for idx, val in mask_idx.items():
                    row[idx] = val
                rows.append(tuple(row))
            try:
                cur.executemany(insert_sql, rows)
            except Exception as exc:  # noqa: BLE001
                raise CopyError(
                    f"insert into {table} failed after {inserted} rows: "
                    + " ".join(str(exc).split())[:500]) from exc
            inserted += len(rows)
    finally:
        # Always restore the target table's state, whatever happened above.
        cleanup = []
        if identity_on:
            cleanup.append(f"SET IDENTITY_INSERT {tbl} OFF")
        if disabled_triggers:
            cleanup.append(f"ENABLE TRIGGER ALL ON {tbl}")
        if disabled_checks:
            # WITH NOCHECK: re-enable without validating, so rows whose parents were
            # not copied stay in (the constraint becomes "not trusted").
            cleanup.append(f"ALTER TABLE {tbl} WITH NOCHECK CHECK CONSTRAINT ALL")
        for stmt in cleanup:
            try:
                cur.execute(stmt)
            except Exception:  # noqa: BLE001 - report below, never mask the real error
                result.setdefault("cleanup_errors", []).append(stmt)
    result["inserted"] = inserted
    result["target_rows_after"] = int(_scalar(dst_conn, f"SELECT COUNT(*) FROM {tbl}") or 0)
    result["duration_ms"] = int((time.monotonic() - started) * 1000)
    result["batch_size"] = size
    return result
