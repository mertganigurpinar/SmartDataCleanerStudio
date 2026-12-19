"""Read table definitions and literal rows from a MySQL data dump."""

import re


class MySQLDumpError(ValueError):
    """The dump uses syntax outside the supported tabular subset."""


_MYSQL_MARKER = re.compile(
    r"^[ \t]*--[^\r\n]*(?:MySQL dump|MariaDB dump|phpMyAdmin SQL Dump)"
    r"|^[ \t]*/\*![0-9]{5,6}\s"
    r"|^[ \t]*SET\s+(?:NAMES\b|(?:@@)?(?:SESSION\s+)?(?:SQL_MODE|TIME_ZONE|FOREIGN_KEY_CHECKS)\b)"
    r"|^[ \t]*(?:CREATE\s+TABLE\b[^\r\n]*)?\)\s*(?:ENGINE|TYPE)\s*="
    r"|^[ \t]*`[^`\r\n]+`[^\r\n]*\bAUTO_INCREMENT\b",
    re.IGNORECASE | re.MULTILINE,
)

_TOKEN = re.compile(
    r"(?P<skip>\s+|--(?=\s|$)[^\r\n]*|\#[^\r\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<identifier>`(?:``|[^`])*`)"
    r"|(?P<hex>0[xX][0-9a-fA-F]+|[xX]'[0-9a-fA-F]*')"
    r"|(?P<bit>[bB]'[01]+')"
    r"""|(?P<string>'(?:\\[\s\S]|''|[^'\\])*'|"(?:\\[\s\S]|""|[^"\\])*")"""
    r"|(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?![\w$])"
    r"|(?P<word>[\w$]+)"
    r"|(?P<symbol>[^\s])"
)
_ESCAPES = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a"}
_COLUMN_CONSTRAINTS = {"PRIMARY", "KEY", "INDEX", "UNIQUE", "FOREIGN", "CONSTRAINT", "CHECK",
                       "FULLTEXT", "SPATIAL"}
_INTEGERS = {"TINYINT", "SMALLINT", "MEDIUMINT", "INT", "INTEGER", "BIGINT", "BIT", "BOOL", "BOOLEAN", "YEAR"}
_APPROXIMATE = {"FLOAT", "DOUBLE", "REAL"}
_BINARY = {"BINARY", "VARBINARY", "TINYBLOB", "BLOB", "MEDIUMBLOB", "LONGBLOB"}


def is_mysql_dump(text):
    return _MYSQL_MARKER.search(text) is not None


def _mysql_tokens(text, checkpoint):
    for index, token in enumerate(_TOKEN.finditer(text)):
        if checkpoint is not None and index % 4096 == 0:
            checkpoint()
        if token.lastgroup != "skip":
            yield token.lastgroup, token.group(), token.start()
    yield "end", "", len(text)


def _mysql_identifier(raw):
    return '"' + raw.replace('"', '""') + '"'


class _MySQLDumpReader:
    def __init__(self, connection, text, checkpoint):
        self.connection = connection
        self.text = text
        self.tokens = _mysql_tokens(text, checkpoint)
        self.current = next(self.tokens)
        self.tables = {}

    def _error(self, message):
        line = self.text.count("\n", 0, self.current[2]) + 1
        return MySQLDumpError(f"Line {line}: {message}")

    def _take(self):
        kind, value, position = self.current
        if kind == "end":
            raise self._error("Unexpected end of dump.")
        self.current = next(self.tokens)
        return kind, value, position

    def _accept(self, value):
        if self.current[0] in ("word", "symbol") and self.current[1].upper() == value:
            self._take()
            return True
        return False

    def _expect(self, value):
        if not self._accept(value):
            raise self._error(f"Expected {value}.")

    def _identifier(self):
        kind, value, _ = self._take()
        if kind == "identifier":
            return value[1:-1].replace("``", "`")
        if kind == "word":
            return value
        raise self._error("Expected a table or column name.")

    def _table_name(self):
        name = self._identifier()
        return self._identifier() if self._accept(".") else name

    def _skip_statement(self):
        while self.current[0] != "end" and not self._accept(";"):
            self._take()

    def read(self):
        while self.current[0] != "end":
            if self._accept(";"):
                continue
            if self._accept("CREATE"):
                if self._accept("TABLE"):
                    self._create_table()
                elif self._accept("DATABASE") or self._accept("SCHEMA"):
                    self._skip_statement()
                else:
                    raise self._error("Only CREATE TABLE definitions are supported.")
            elif self._accept("INSERT"):
                self._insert_rows()
            elif self._accept("ALTER"):
                self._alter_table()
            elif self._accept("DROP"):
                self._expect("TABLE")
                self._skip_statement()
            elif self._accept("SET"):
                self._skip_session_setting()
            elif self.current[0] == "word" and self.current[1].upper() in {
                "USE", "LOCK", "UNLOCK", "START", "COMMIT",
            }:
                self._skip_statement()
            else:
                raise self._error(f"Unsupported statement ({self.current[1]}).")
        if not self.tables:
            raise self._error("No table definitions were found.")

    def _skip_session_setting(self):
        while self.current[0] != "end" and not self._accept(";"):
            _, value, _ = self._take()
            if "NO_BACKSLASH_ESCAPES" in value.upper():
                raise self._error("The NO_BACKSLASH_ESCAPES SQL mode is not supported.")

    def _skip_column_attributes(self, end_symbols=(",", ")")):
        depth = 0
        keywords = set()
        while self.current[0] != "end":
            kind, value, _ = self.current
            if kind == "symbol":
                if not depth and value in end_symbols:
                    return keywords
                if value == "(":
                    depth += 1
                elif value == ")":
                    depth -= 1
                elif value == ";":
                    break
            elif kind == "word" and not depth:
                keywords.add(value.upper())
            self._take()
        if not depth and ";" in end_symbols and self.current[0] == "end":
            return keywords
        raise self._error("Incomplete table definition.")

    def _alter_table(self):
        self._expect("TABLE")
        name = self._table_name()
        if name.casefold() not in self.tables:
            raise self._error(f"Missing table definition ({name}).")
        _, columns = self.tables[name.casefold()]
        while True:
            if self._accept("ADD"):
                if self.current[0] != "word" or self.current[1].upper() not in _COLUMN_CONSTRAINTS:
                    raise self._error("Only index and constraint metadata can be added.")
                self._skip_column_attributes((",", ";"))
            elif self._accept("MODIFY"):
                self._accept("COLUMN")
                column = self._identifier().casefold()
                data_type = self._identifier().upper()
                attributes = self._skip_column_attributes((",", ";"))
                if (column not in columns or data_type != columns[column][1]
                        or "AUTO_INCREMENT" not in attributes or attributes & {"AFTER", "FIRST"}):
                    raise self._error("Only AUTO_INCREMENT column metadata can be modified.")
            elif self._accept("AUTO_INCREMENT"):
                self._expect("=")
                kind, value, _ = self._take()
                if kind != "number" or not value.isdecimal():
                    raise self._error("Expected an AUTO_INCREMENT counter.")
            elif self._accept("ENABLE") or self._accept("DISABLE"):
                self._expect("KEYS")
            else:
                raise self._error("Only index, constraint and AUTO_INCREMENT metadata can be altered.")
            if not self._accept(","):
                break
        if self.current[0] != "end":
            self._expect(";")

    def _create_table(self):
        if self._accept("IF"):
            self._expect("NOT")
            self._expect("EXISTS")
        name = self._table_name()
        self._expect("(")
        columns = {}
        while True:
            kind, value, _ = self.current
            if kind != "word" or value.upper() not in _COLUMN_CONSTRAINTS:
                column = self._identifier()
                data_type = self._identifier().upper()
                if column.casefold() in columns:
                    raise self._error(f"Duplicate column {column}.")
                columns[column.casefold()] = column, data_type
            self._skip_column_attributes()
            if not self._accept(","):
                break
        self._expect(")")
        self._skip_statement()
        if not columns or name.casefold() in self.tables:
            raise self._error(f"Missing columns or duplicate table name ({name}).")
        # BLOB affinity keeps bound integers, binary data and exact decimal text as supplied.
        definition = ", ".join(_mysql_identifier(column) + " BLOB" for column, _ in columns.values())
        self.connection.execute(f"CREATE TABLE {_mysql_identifier(name)} ({definition})")
        self.tables[name.casefold()] = (name, columns)

    def _insert_rows(self):
        self._expect("INTO")
        requested = self._table_name()
        if requested.casefold() not in self.tables:
            raise self._error(f"Missing table definition ({requested}).")
        table, columns = self.tables[requested.casefold()]
        names = list(columns)
        if self._accept("("):
            names = [self._identifier().casefold()]
            while self._accept(","):
                names.append(self._identifier().casefold())
            self._expect(")")
        if set(names) != set(columns) or len(names) != len(columns):
            raise self._error(f"INSERT must specify every column of {table} exactly once.")
        self._expect("VALUES")
        target_columns = ", ".join(_mysql_identifier(columns[name][0]) for name in names)
        placeholders = ", ".join("?" for _ in names)
        statement = f"INSERT INTO {_mysql_identifier(table)} ({target_columns}) VALUES ({placeholders})"
        types = [columns[name][1] for name in names]
        batch = []
        while True:
            self._expect("(")
            row = [self._value(types[0])]
            for data_type in types[1:]:
                self._expect(",")
                row.append(self._value(data_type))
            self._expect(")")
            batch.append(row)
            if len(batch) >= 1000:
                self.connection.executemany(statement, batch)
                batch.clear()
            if not self._accept(","):
                break
        if self.current[0] != "end":
            self._expect(";")
        if batch:
            self.connection.executemany(statement, batch)

    def _value(self, data_type):
        kind, value, _ = self._take()
        if kind == "word" and value.upper() in ("NULL", "TRUE", "FALSE"):
            return {"NULL": None, "TRUE": 1, "FALSE": 0}[value.upper()]
        if kind == "hex":
            digits = value[2:] if value.lower().startswith("0x") else value[2:-1]
            if data_type in _INTEGERS:
                return self._bounded_integer(int(digits, 16))
            return bytes.fromhex(digits.zfill(len(digits) + len(digits) % 2))
        if kind == "bit":
            return self._bounded_integer(int(value[2:-1], 2))
        if kind == "string":
            quote = value[0]
            value = re.sub(r"\\([\s\S])|" + quote * 2,
                           lambda match: _ESCAPES.get(match[1], match[1]) if match[1] else quote,
                           value[1:-1])
            if data_type in _BINARY:
                return value.encode("utf-8")
        elif kind != "number":
            raise self._error("Only literal INSERT values are supported.")
        if data_type in _INTEGERS and re.fullmatch(r"[+-]?\d+", value):
            return self._bounded_integer(int(value))
        if data_type in _APPROXIMATE:
            return float(value)
        # Keep decimals and text verbatim rather than coercing them through a float.
        return value

    @staticmethod
    def _bounded_integer(value):
        return value if -(2 ** 63) <= value < 2 ** 63 else str(value)


def load_mysql_dump(connection, text, checkpoint=None):
    _MySQLDumpReader(connection, text, checkpoint).read()
