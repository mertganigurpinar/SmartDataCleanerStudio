"""Readers shared by the application and exported Python scripts."""

import json
import sqlite3
from contextlib import closing, contextmanager
from itertools import islice
from pathlib import Path

import numpy as np
import pandas as pd

from core.mysql_dump import MySQLDumpError, is_mysql_dump, load_mysql_dump


SQLITE_EXTENSIONS = (".sqlite", ".sqlite3", ".db")
SQL_EXTENSIONS = (*SQLITE_EXTENSIONS, ".sql")


def _nested_as_text(value):
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, (list, tuple, dict, set)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return value


def read_records(path, kind, nrows=None):
    if kind == "parquet":
        from pyarrow.parquet import ParquetFile

        with ParquetFile(path) as file:
            if nrows is None:
                frame = file.read().to_pandas()
            else:
                batch = next(file.iter_batches(batch_size=max(1, nrows)), None)
                frame = (batch if batch is not None else file.schema_arrow.empty_table()).to_pandas()
                frame = frame.head(nrows)
    else:
        with open(path, encoding="utf-8-sig") as stream:
            if kind == "jsonl":
                lines = (line for line in stream if line.strip())
                records = [json.loads(line) for line in islice(lines, nrows)]
            else:
                records = json.load(stream)
                if isinstance(records, dict):
                    records = [records]
                if not isinstance(records, list):
                    raise ValueError("JSON içeriği bir nesne veya nesne dizisi olmalı.")
                records = records[:nrows]
        if not all(isinstance(item, dict) for item in records):
            raise ValueError("JSON kayıtlarının her biri bir nesne olmalı.")
        frame = pd.DataFrame.from_records(records)
    for index, dtype in enumerate(frame.dtypes):
        if pd.api.types.is_object_dtype(dtype):
            frame.isetitem(index, frame.iloc[:, index].map(_nested_as_text))
    return frame


_READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
_DUMP_ACTIONS = _READ_ACTIONS | {
    sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_VIEW,
    sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_TRANSACTION,
}
_UNSAFE_FUNCTIONS = {"load_extension", "readfile", "writefile", "fts3_tokenizer"}


def _authorize(allow_dump=False):
    actions = _DUMP_ACTIONS if allow_dump else _READ_ACTIONS

    def authorizer(action, name, argument, _database, _trigger):
        if action == sqlite3.SQLITE_FUNCTION and (argument or "").lower() in _UNSAFE_FUNCTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and (name or "").lower().startswith("pragma_"):
            return sqlite3.SQLITE_DENY
        if allow_dump and action == sqlite3.SQLITE_PRAGMA and name == "foreign_keys":
            return sqlite3.SQLITE_IGNORE
        return sqlite3.SQLITE_OK if action in actions else sqlite3.SQLITE_DENY

    return authorizer


def _read_only(connection):
    connection.set_authorizer(None)
    connection.execute("PRAGMA query_only = ON")
    connection.set_authorizer(_authorize())


def _install_checkpoint(connection, checkpoint):
    if checkpoint is None:
        return

    def check_progress():
        try:
            checkpoint()
        except Exception:
            return 1
        return 0

    connection.set_progress_handler(check_progress, 2_000)


def _select_frame(connection, query, nrows=None):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Bir SELECT sorgusu girin.")
    cursor = connection.execute(query)
    if cursor.description is None:
        raise ValueError("SQL işlemi tablo sonucu döndürmedi.")
    columns = [column[0] for column in cursor.description]
    rows = [] if nrows == 0 else cursor.fetchmany(nrows) if nrows is not None else cursor.fetchall()
    if rows:
        # pandas otherwise casts integer columns containing NULL through a lossy float.
        series = []
        for values in zip(*rows):
            nullable_integer = None in values and any(type(v) is int for v in values) and all(
                v is None or type(v) is int for v in values
            )
            series.append(pd.Series(values, dtype="Int64" if nullable_integer else None))
        frame = pd.concat(series, axis=1)
        frame.columns = columns
        return frame
    return pd.DataFrame.from_records(rows, columns=columns, coerce_float=True)


def query_dataframe(frame, query, checkpoint=None):
    """Execute a read-only SQLite query over a temporary copy named veri."""
    return query_tables({"veri": frame}, query, checkpoint)


@contextmanager
def open_workspace_tables(tables, checkpoint=None):
    """Materialize the workspace once and expose a read-only SQLite connection."""
    with closing(sqlite3.connect(":memory:")) as connection:
        try:
            for name, frame in tables.items():
                if checkpoint is not None:
                    checkpoint()
                frame.head(0).to_sql(name, connection, index=False)
                for start in range(0, len(frame), 10_000):
                    if checkpoint is not None:
                        checkpoint()
                    frame.iloc[start:start + 10_000].to_sql(
                        name, connection, index=False, if_exists="append",
                    )
            _install_checkpoint(connection, checkpoint)
            _read_only(connection)
            yield connection
        except sqlite3.Error as exc:
            if checkpoint is not None:
                checkpoint()
            raise ValueError(f"Sorgu çalıştırılamadı. Açık tablolarla tek bir salt okunur sorgu kullanın. ({exc})") from exc


def read_workspace_result(connection, query, nrows=None):
    result = _select_frame(connection, query, nrows)
    return result.replace([float("inf"), float("-inf")], float("nan"))


def query_tables(tables, query, checkpoint=None, *, nrows=None):
    """Run one read-only query over snapshots of the supplied tables."""
    with open_workspace_tables(tables, checkpoint) as connection:
        return read_workspace_result(connection, query, nrows)


@contextmanager
def _open_sql_source(path, database=None, checkpoint=None, *, mysql_only=False):
    script = Path(path).suffix.lower() == ".sql"
    dump = script and not database
    if mysql_only and not dump:
        raise MySQLDumpError("A MySQL .sql data dump is required.")
    target = ":memory:" if dump else Path(database or path).resolve().as_uri() + "?mode=ro"
    mysql = False

    with closing(sqlite3.connect(target, uri=not dump)) as connection:
        connection.execute("PRAGMA trusted_schema = OFF")
        _install_checkpoint(connection, checkpoint)
        try:
            if dump:
                text = Path(path).read_text(encoding="utf-8-sig")
                mysql = is_mysql_dump(text)
                if mysql_only and not mysql:
                    raise MySQLDumpError("A MySQL .sql data dump is required.")
                if mysql:
                    try:
                        load_mysql_dump(connection, text, checkpoint)
                    except sqlite3.Error as exc:
                        if checkpoint is not None:
                            checkpoint()
                        raise MySQLDumpError(str(exc)) from exc
                else:
                    connection.set_authorizer(_authorize(allow_dump=True))
                    connection.executescript(text)
            _read_only(connection)

            names = [row[0] for row in connection.execute(
                "SELECT name FROM sqlite_schema WHERE type IN ('table', 'view') "
                "AND name NOT GLOB 'sqlite_*' ORDER BY name COLLATE NOCASE, name"
            )]
            yield connection, names, mysql
        except sqlite3.Error as exc:
            if checkpoint is not None:
                checkpoint()
            if dump and not mysql:
                raise ValueError(
                    f"SQLite veri dökümü okunamadı. Bir sorgu dosyası için SQLite veritabanı seçin. ({exc})"
                ) from exc
            raise ValueError(f"SQLite sorgusu okunamadı. Tek bir salt okunur sorgu kullanın. ({exc})") from exc


def _read_named_table(connection, name, nrows=None):
    identifier = name.replace('"', '""')
    return _select_frame(connection, f'SELECT * FROM "{identifier}"', nrows)


def read_sql_source(path, *, table=None, query=None, database=None, nrows=None, checkpoint=None):
    """Read a result and its table metadata from a database or data dump."""
    with _open_sql_source(path, database, checkpoint) as (connection, names, mysql):
        if database and Path(path).suffix.lower() == ".sql" and query is None:
            query = Path(path).read_text(encoding="utf-8-sig")
        selected = None
        if query is None:
            if not names:
                raise ValueError("Okunabilecek bir tablo veya görünüm bulunamadı.")
            selected = table if table is not None else names[0]
            if selected not in names:
                raise ValueError(f"Tablo veya görünüm bulunamadı: {selected}")
            frame = _read_named_table(connection, selected, nrows)
        else:
            frame = _select_frame(connection, query, nrows)
        return frame, names, selected, "mysql" if mysql else "sqlite"


def read_mysql_tables(path, tables, checkpoint=None):
    """Yield selected tables in order from a single in-memory import of the dump."""
    with _open_sql_source(path, checkpoint=checkpoint, mysql_only=True) as (connection, names, _):
        known = set(names)
        for table in tables:
            if table not in known:
                raise MySQLDumpError(f"Table not found: {table}")
        for table in tables:
            if checkpoint is not None:
                checkpoint()
            yield table, _read_named_table(connection, table), names
