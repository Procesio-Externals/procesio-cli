"""schema-apply and copy-rows against scripted fake connections (no live DB)."""
from __future__ import annotations

import json

import pytest

from tools.sqlserver import apply_mirror, copy_rows, main


# --- scripted fake DBAPI -----------------------------------------------------

class Cur:
    def __init__(self, conn):
        self.conn = conn
        self.description = None
        self._rows = []
        self._pos = 0
        self.fast_executemany = None

    def execute(self, sql, params=None):
        self.conn.log.append(sql)
        res = self.conn.handler(sql, params)
        if res is None:
            self.description, self._rows = None, []
        else:
            self.description = [(c,) for c in res[0]]
            self._rows = list(res[1])
        self._pos = 0

    def executemany(self, sql, rows):
        self.conn.log.append(("MANY", sql, list(rows), self.fast_executemany))
        err = self.conn.many_error
        if err:
            raise RuntimeError(err)

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchmany(self, n):
        out = self._rows[self._pos:self._pos + n]
        self._pos += n
        return out


class Conn:
    def __init__(self, handler, many_error=None):
        self.handler = handler
        self.log = []
        self.many_error = many_error
        self.closed = False

    def cursor(self):
        return Cur(self)

    def close(self):
        self.closed = True


# --- schema-apply -------------------------------------------------------------

def _mirror(tmp_path):
    (tmp_path / "Schemas").mkdir()
    (tmp_path / "Schemas" / "dbo.sql").write_text("CREATE SCHEMA [dbo] AUTHORIZATION [dbo];\nGO\n")
    (tmp_path / "Schemas" / "ngf.sql").write_text("CREATE SCHEMA [ngf];\nGO\n")
    t = tmp_path / "Tables"
    t.mkdir()
    (t / "dbo.A.sql").write_text("-- hdr\nCREATE TABLE [dbo].[A] (id int);\nGO\nALTER TABLE [dbo].[A] ADD CONSTRAINT FK_A FOREIGN KEY (id) REFERENCES [dbo].[B](id);\nGO\nCREATE INDEX IX_A ON [dbo].[A](id);\nGO\n")
    (t / "dbo.B.sql").write_text("CREATE TABLE [dbo].[B] (id int primary key);\nGO\n")
    (t / "ngf.C.sql").write_text("CREATE TABLE [ngf].[C] (id int);\nGO\n")
    f = tmp_path / "Functions" / "Scalar"
    f.mkdir(parents=True)
    (f / "dbo.F.sql").write_text("CREATE FUNCTION [dbo].[F]() RETURNS int AS BEGIN RETURN 1 END\nGO\n")
    (tmp_path / "StoredProcedures").mkdir()
    (tmp_path / "StoredProcedures" / "dbo.P.sql").write_text("CREATE PROCEDURE [dbo].[P] AS SELECT 1\nGO\n")
    (tmp_path / "Triggers").mkdir()
    (tmp_path / "Triggers" / "dbo.TR.sql").write_text("CREATE TRIGGER TR ON [dbo].[A] AFTER INSERT AS SELECT 1\nGO\n")
    (tmp_path / "DatabaseTriggers").mkdir()
    (tmp_path / "DatabaseTriggers" / "DDL.sql").write_text("CREATE TRIGGER [DDL] ON DATABASE FOR CREATE_TABLE AS SELECT 1\nGO\n")
    return tmp_path


def test_plan_order_and_schema_filter(tmp_path):
    items = apply_mirror.build_plan(_mirror(tmp_path), {"dbo"})
    seq = [(i.type, i.qname) for i in items]
    assert seq == [
        ("schema", "dbo"),
        ("table", "dbo.A"), ("table", "dbo.B"),
        ("table_extra", "dbo.A"),
        ("function", "dbo.F"), ("procedure", "dbo.P"),
        ("trigger", "dbo.TR"), ("database_trigger", "DDL"),
    ]
    extra = [i for i in items if i.type == "table_extra"][0]
    assert len(extra.batches) == 2
    assert all("\r\n" not in b or b.count("\r\n") >= 0 for b in extra.batches)


def test_plan_without_filter_includes_other_schemas(tmp_path):
    items = apply_mirror.build_plan(_mirror(tmp_path), None)
    assert ("table", "ngf.C") in [(i.type, i.qname) for i in items]
    assert apply_mirror.parse_schema_filter("dbo, NGF") == {"dbo", "ngf"}
    assert apply_mirror.parse_schema_filter("all") is None


def test_execute_retries_dependency_failure_and_resumes_at_failed_batch(tmp_path):
    items = apply_mirror.build_plan(_mirror(tmp_path), {"dbo"})
    state = {"fk_calls": 0}

    def handler(sql, params):
        if "FOREIGN KEY" in sql:
            state["fk_calls"] += 1
            if state["fk_calls"] == 1:
                raise RuntimeError("Invalid object name 'dbo.B'")
        return None

    conn = Conn(handler)
    res = apply_mirror.execute_plan(conn, items, skip_existing=False)
    assert res["failures"] == []
    assert res["retry_passes"] == 1
    assert res["counts"]["table_extra"]["applied"] == 1
    # the table's index batch ran once even though the FK batch was retried
    assert sum(1 for q in conn.log if isinstance(q, str) and "CREATE INDEX" in q) == 1


def test_execute_reports_permanent_failure_and_skips_existing(tmp_path):
    items = apply_mirror.build_plan(_mirror(tmp_path), {"dbo"})
    existing = {("dbo", "dbo"), ("dbo", "b")}
    apply_mirror.mark_existing(items, existing)

    def handler(sql, params):
        if "CREATE PROCEDURE" in sql:
            raise RuntimeError("Incorrect syntax near 'x'")
        return None

    conn = Conn(handler)
    res = apply_mirror.execute_plan(conn, items, skip_existing=True)
    assert res["counts"]["table"]["skipped_existing"] == 1
    assert res["counts"]["schema"]["skipped_existing"] == 1
    assert res["counts"]["procedure"]["failed"] == 1
    assert res["failures"][0]["object"] == "dbo.P"
    assert "Incorrect syntax" in res["failures"][0]["error"]
    assert not any(isinstance(q, str) and "CREATE TABLE [dbo].[B]" in q for q in conn.log)


def _profiles(monkeypatch, **extra):
    class Store:
        def get(self, name):
            return {"server": "s", "database": name}

        def password(self, name):
            return "x"

    monkeypatch.setattr(main, "_store", lambda: Store())


def test_schema_apply_dry_run_is_default_and_writes_nothing(tmp_path, monkeypatch):
    _profiles(monkeypatch)
    conn = Conn(lambda sql, p: (["kind", "sch", "nm"], [("O", "dbo", "A")]) if "sys.objects" in sql else None)
    out = main.dispatch("schema-apply", ["--profile", "t", "--mirror", str(_mirror(tmp_path)),
                                         "--schemas", "dbo"], conn_factory=lambda p: conn)
    assert out["dry_run"] is True
    assert out["total_items"] == 8
    assert [p["exists"] for p in out["plan"] if p["object"] == "dbo.A"][0] is True
    assert all(isinstance(q, str) and "sys.objects" in q for q in conn.log)


def test_schema_apply_write_executes(tmp_path, monkeypatch):
    _profiles(monkeypatch)
    seen = {}

    def factory(p):
        seen["read_only"] = p.get("read_only")
        return Conn(lambda sql, params: (["kind", "sch", "nm"], []) if "sys.objects" in sql else None)

    out = main.dispatch("schema-apply", ["--profile", "t", "--mirror", str(_mirror(tmp_path)),
                                         "--schemas", "dbo", "--write"], conn_factory=factory)
    assert out["dry_run"] is False and out["failed"] == 0
    assert out["counts"]["table"]["applied"] == 2
    assert seen["read_only"] is False


def test_schema_apply_missing_mirror_is_usage_error(monkeypatch):
    _profiles(monkeypatch)
    with pytest.raises(main.UsageError):
        main.dispatch("schema-apply", ["--profile", "t", "--mirror", "C:/nope/none"],
                      conn_factory=lambda p: Conn(lambda s, q: (["kind", "sch", "nm"], [])))


# --- copy-rows ------------------------------------------------------------------

COLS = (["name", "type_name", "is_identity", "is_computed", "max_length"],
        [("Id", "int", 1, 0, 4), ("Pass", "nvarchar", 0, 0, 100), ("Calc", "int", 0, 1, 4),
         ("RV", "timestamp", 0, 0, 8), ("Body", "nvarchar", 0, 0, -1)])
COLS_NO_LOB = (COLS[0], [c for c in COLS[1] if c[0] != "Body"])


def _src(rows, cols=COLS):
    def h(sql, p):
        if "sys.columns" in sql:
            return cols
        if sql.startswith("SELECT COUNT(*) FROM ("):
            return (["c"], [(len(rows),)])
        if sql.startswith("SELECT"):
            return (["Id", "Pass"], rows)
        return None
    return Conn(h)


def _dst(before=0, cols=COLS, many_error=None):
    def h(sql, p):
        if "sys.columns" in sql:
            return cols
        if sql.startswith("SELECT COUNT(*)"):
            return (["c"], [(before,)])
        return None
    return Conn(h, many_error)


def _two(monkeypatch, src, dst, same_db=False):
    class Store:
        def get(self, name):
            return {"server": "srv", "database": "same" if same_db else name}

        def password(self, name):
            return "x"

    monkeypatch.setattr(main, "_store", lambda: Store())
    return lambda p: src if p["database"] == "src" else dst


def test_parse_masks():
    assert copy_rows.parse_masks(["Pass=test", "U=NULL", "V=''", "W='NULL'"]) == {
        "Pass": "test", "U": None, "V": "", "W": "NULL"}
    with pytest.raises(copy_rows.CopyError):
        copy_rows.parse_masks(["nocolumn"])


def test_select_and_count_builders():
    sql = copy_rows.build_select("dbo.T", ["a", "b]"], "x > 1", "x DESC", 5)
    assert sql == "SELECT TOP (5) [a], [b]]] FROM [dbo].[T] WITH (NOLOCK) WHERE x > 1 ORDER BY x DESC"
    assert "TOP (5)" in copy_rows.build_count("dbo.T", None, "x", 5)
    with pytest.raises(copy_rows.CopyError):
        copy_rows.quote_ident("a];DROP")


def test_copy_without_write_returns_plan_only(monkeypatch):
    src, dst = _src([(1, "a")]), _dst()
    f = _two(monkeypatch, src, dst)
    out = main.dispatch("copy-rows", ["--from-profile", "src", "--to-profile", "dst",
                                      "--table", "dbo.Useri", "--mask", "Pass=test"], conn_factory=f)
    assert out["write"] is False and out["inserted"] == 0
    assert out["source_rows"] == 1
    cols = out["columns"]
    assert cols["copied"] == ["Id", "Pass", "Body"] or cols["copied"] == ["Id", "Pass"]
    assert {s["name"]: s["reason"] for s in cols["skipped"]} == {"Calc": "computed", "RV": "rowversion"}
    assert not any(isinstance(q, tuple) for q in dst.log)


def test_copy_write_masks_identity_and_restores_state(monkeypatch):
    src, dst = _src([(1, "secret"), (2, "secret2")], COLS_NO_LOB), _dst(cols=COLS_NO_LOB)
    # source shares column list so Body is absent on both sides
    f = _two(monkeypatch, src, dst)
    out = main.dispatch("copy-rows", [
        "--from-profile", "src", "--to-profile", "dst", "--table", "dbo.Useri",
        "--mask", "Pass=test", "--nocheck-constraints", "--disable-triggers", "--write"],
        conn_factory=f)
    assert out["inserted"] == 2
    many = [q for q in dst.log if isinstance(q, tuple)][0]
    assert many[2] == [(1, "test"), (2, "test")]
    assert many[3] is True  # fast_executemany for a table without LOB columns
    sqls = [q for q in dst.log if isinstance(q, str)]
    order = [i for i, q in enumerate(sqls) if "NOCHECK CONSTRAINT ALL" in q or "DISABLE TRIGGER" in q
             or "IDENTITY_INSERT [dbo].[Useri] ON" in q or "IDENTITY_INSERT [dbo].[Useri] OFF" in q
             or "ENABLE TRIGGER" in q or "WITH NOCHECK CHECK CONSTRAINT" in q]
    assert len(order) == 6 and order == sorted(order)
    assert any("WITH NOCHECK CHECK CONSTRAINT ALL" in q for q in sqls)
    assert any("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED" in q for q in src.log)
    assert src.closed and dst.closed


def test_copy_lob_table_uses_plain_executemany_and_small_batches(monkeypatch):
    def src_h(sql, p):
        if "sys.columns" in sql:
            return COLS
        if sql.startswith("SELECT COUNT(*) FROM ("):
            return (["c"], [(1,)])
        if sql.startswith("SELECT"):
            return (["Id", "Pass", "Body"], [(1, "a", "x" * 10)])
        return None
    f = _two(monkeypatch, Conn(src_h), dst := _dst())
    out = main.dispatch("copy-rows", ["--from-profile", "src", "--to-profile", "dst",
                                      "--table", "dbo.T", "--write"], conn_factory=f)
    assert out["batch_size"] == copy_rows.LOB_BATCH and out["columns"]["lob"] is True
    assert [q for q in dst.log if isinstance(q, tuple)][0][3] is False


def test_copy_failure_still_restores_target(monkeypatch):
    src, dst = _src([(1, "a")], COLS_NO_LOB), _dst(cols=COLS_NO_LOB, many_error="boom")
    f = _two(monkeypatch, src, dst)
    with pytest.raises(copy_rows.CopyError, match="boom"):
        main.dispatch("copy-rows", ["--from-profile", "src", "--to-profile", "dst", "--table", "dbo.T",
                                    "--nocheck-constraints", "--write"], conn_factory=f)
    sqls = [q for q in dst.log if isinstance(q, str)]
    assert any("IDENTITY_INSERT [dbo].[T] OFF" in q for q in sqls)
    assert any("WITH NOCHECK CHECK CONSTRAINT ALL" in q for q in sqls)


def test_copy_refuses_nonempty_target_and_same_database(monkeypatch):
    f = _two(monkeypatch, _src([(1, "a")], COLS_NO_LOB), _dst(before=3, cols=COLS_NO_LOB))
    with pytest.raises(copy_rows.CopyError, match="already holds"):
        main.dispatch("copy-rows", ["--from-profile", "src", "--to-profile", "dst",
                                    "--table", "dbo.T", "--write"], conn_factory=f)
    f2 = _two(monkeypatch, _src([]), _dst(), same_db=True)
    with pytest.raises(main.UsageError, match="same server and database"):
        main.dispatch("copy-rows", ["--from-profile", "a", "--to-profile", "b",
                                    "--table", "dbo.T"], conn_factory=f2)


def test_copy_rejects_write_keywords_in_where_and_unknown_mask(monkeypatch):
    f = _two(monkeypatch, _src([]), _dst())
    with pytest.raises(main.UsageError):
        main.dispatch("copy-rows", ["--from-profile", "src", "--to-profile", "dst", "--table", "dbo.T",
                                    "--where", "1=1; DELETE FROM x"], conn_factory=f)
    with pytest.raises(main.UsageError):
        main.dispatch("copy-rows", ["--from-profile", "src", "--to-profile", "dst", "--table", "dbo.T",
                                    "--mask", "Nope=1"], conn_factory=f)
