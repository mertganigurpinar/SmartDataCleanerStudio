"""Key diagnostics for a preview with one equality JOIN between workspace tables."""

from dataclasses import dataclass
import re
import sqlite3

from core.structured_source import open_workspace_tables, read_workspace_result


_TOKENS = re.compile(
    r"(?P<ignored>\s+|--[^\r\n]*|/\*[\s\S]*?\*/)"
    r"""|"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\]|'(?:[^']|'')*'"""
    r"|==|[^\W\d][\w$]*|[^\s]"
)
_BARE_NAME = re.compile(r"[^\W\d][\w$]*\Z")
_IDENTIFIER_TRANSLATION = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_CLAUSES = {"WHERE", "GROUP", "HAVING", "WINDOW", "ORDER", "LIMIT", ";"}
_COMPOUND = {"UNION", "INTERSECT", "EXCEPT"}
_JOIN_TYPES = {"INNER", "LEFT", "RIGHT", "FULL"}
KEY_LIMIT_PER_SIDE = 20


class UnsupportedJoin(ValueError):
    """The preview is valid but its JOIN exceeds the supported diagnostic syntax."""


@dataclass(frozen=True)
class JoinInput:
    table: str
    alias: str
    columns: tuple[str, ...]


@dataclass(frozen=True)
class KeyMatches:
    values: tuple
    source_rows: int
    matches_per_row: int


@dataclass
class JoinSide:
    source: JoinInput
    unmatched_rows: int = 0
    multiple_keys: int = 0
    examples: tuple[KeyMatches, ...] = ()


def _quote(value):
    return '"' + value.replace('"', '""') + '"'


def _identifier(token):
    if token and token[0] in ('"', "`", "[") and len(token) > 1:
        return token[1:-1] if token[0] == "[" else token[1:-1].replace(token[0] * 2, token[0])
    if _BARE_NAME.fullmatch(token):
        return token
    raise UnsupportedJoin()


def _name_key(name):
    return name.translate(_IDENTIFIER_TRANSLATION)


def _top_level(tokens):
    depth = 0
    for index, token in enumerate(tokens):
        if token == ")":
            depth -= 1
        if depth == 0:
            yield index, token.upper()
        if token == "(":
            depth += 1


def _relation(tokens, tables):
    if len(tokens) == 3 and tokens[1].upper() == "AS":
        tokens = [tokens[0], tokens[2]]
    if not 1 <= len(tokens) <= 2:
        raise UnsupportedJoin()
    name = _identifier(tokens[0])
    alias = _identifier(tokens[-1])
    actual = next((table for table in tables if _name_key(table) == _name_key(name)), None)
    if actual is None:
        raise UnsupportedJoin()
    return actual, alias


def _conditions(tokens):
    """Yield simple equality terms from a parenthesized conjunction."""
    while tokens and tokens[0] == "(":
        end = next((i for i, word in _top_level(tokens) if word == ")"), None)
        if end != len(tokens) - 1:
            break
        tokens = tokens[1:-1]
    start = 0
    for index, token in _top_level(tokens):
        if token == "AND":
            yield from _conditions(tokens[start:index])
            start = index + 1
    if start:
        yield from _conditions(tokens[start:])
    else:
        yield tokens


def _resolve_column(tokens, relations, columns):
    if len(tokens) == 3 and tokens[1] == ".":
        qualifier = _name_key(_identifier(tokens[0]))
        name = _name_key(_identifier(tokens[2]))
        matches = [(side, names[name]) for side, ((_, alias), names) in enumerate(zip(relations, columns))
                   if qualifier == _name_key(alias) and name in names]
    elif len(tokens) == 1:
        name = _name_key(_identifier(tokens[0]))
        matches = [(side, names[name]) for side, names in enumerate(columns) if name in names]
    else:
        raise UnsupportedJoin()
    if len(matches) != 1:
        raise UnsupportedJoin()
    return matches[0]


def _parse_join(tokens, tables):
    outer = dict(_top_level(tokens))
    start = next((i for i, word in outer.items() if word == "FROM"), None)
    if not tokens or tokens[0].upper() != "SELECT" or start is None or _COMPOUND.intersection(outer.values()):
        raise UnsupportedJoin()
    end = next((i for i, word in outer.items() if i > start and word in _CLAUSES), len(tokens))
    joins = [i for i, word in outer.items() if start < i < end and word == "JOIN"]
    if len(joins) != 1:
        raise UnsupportedJoin()
    join = joins[0]
    separator = next((i for i, word in outer.items() if join < i < end and word in {"ON", "USING"}), None)
    if separator is None:
        raise UnsupportedJoin()
    left = tokens[start + 1:join]
    if left and left[-1].upper() == "OUTER":
        left.pop()
    if left and left[-1].upper() in _JOIN_TYPES:
        left.pop()
    if left and left[-1].upper() in {"NATURAL", "CROSS"}:
        raise UnsupportedJoin()
    relations = [_relation(left, tables), _relation(tokens[join + 1:separator], tables)]
    if _name_key(relations[0][1]) == _name_key(relations[1][1]):
        raise UnsupportedJoin()
    columns = [{_name_key(str(column)): str(column) for column in tables[table].columns}
               for table, _ in relations]
    keys = [[], []]
    condition = tokens[separator + 1:end]
    if outer[separator] == "USING":
        if len(condition) < 3 or condition[0] != "(" or condition[-1] != ")" or any(
            token != "," for token in condition[2:-1:2]
        ) or len(condition) % 2 == 0:
            raise UnsupportedJoin()
        for token in condition[1:-1:2]:
            name = _name_key(_identifier(token))
            for source, names in zip(keys, columns):
                if name not in names:
                    raise UnsupportedJoin()
                source.append(names[name])
    else:
        for term in _conditions(condition):
            equality = [i for i, word in _top_level(term) if word in {"=", "=="}]
            if len(equality) != 1:
                raise UnsupportedJoin()
            split = equality[0]
            a, key_a = _resolve_column(term[:split], relations, columns)
            b, key_b = _resolve_column(term[split + 1:], relations, columns)
            if a == b:
                raise UnsupportedJoin()
            keys[a].append(key_a)
            keys[b].append(key_b)
    return tuple(JoinInput(table, alias, tuple(names)) for (table, alias), names in zip(relations, keys))


def _read_summary(connection, inputs):
    left, right = inputs
    key_names = [f"k{i}" for i in range(len(left.columns))]
    key_list = ", ".join(key_names)
    equal = " AND ".join(f"l.{key} = r.{key}" for key in key_names)
    group_tables = []
    for label, source in zip(("l", "r"), inputs):
        selection = ", ".join(f"{_quote(name)} AS {key}" for name, key in zip(source.columns, key_names))
        original_keys = ", ".join(_quote(name) for name in source.columns)
        group_tables.append(
            f"{label} AS (SELECT {selection}, COUNT(*) AS n FROM {_quote(source.table)} GROUP BY {original_keys})"
        )
    match_queries = []
    for side, (one, other) in enumerate((("l", "r"), ("r", "l"))):
        keys = ", ".join(f"{one}.{key}" for key in key_names)
        match_queries.append(
            f"SELECT {side} AS side, {keys}, {one}.n AS source_rows, "
            f"COALESCE(SUM({other}.n), 0) AS hits "
            f"FROM {one} LEFT JOIN {other} ON {equal} GROUP BY {keys}"
        )
    statement = f"""
        WITH {', '.join(group_tables)},
        matches AS ({' UNION ALL '.join(match_queries)}),
        ranked AS (
            SELECT side, {key_list}, source_rows, hits,
                SUM(CASE WHEN hits = 0 THEN source_rows ELSE 0 END) OVER (PARTITION BY side) AS unmatched,
                SUM(hits > 1) OVER (PARTITION BY side) AS multiple,
                ROW_NUMBER() OVER (PARTITION BY side ORDER BY hits DESC, {key_list}) AS rank
            FROM matches
        )
        SELECT side, {key_list}, source_rows, hits, unmatched, multiple
        FROM ranked WHERE rank = 1 OR (hits > 1 AND rank <= ?)
        ORDER BY side, rank
    """
    sides = [JoinSide(source) for source in inputs]
    samples = [[], []]
    for side, *row in connection.execute(statement, (KEY_LIMIT_PER_SIDE,)):
        *values, source_rows, hits, unmatched, multiple = row
        sides[side].unmatched_rows = unmatched
        sides[side].multiple_keys = multiple
        if hits > 1:
            samples[side].append(KeyMatches(tuple(values), source_rows, hits))
    for side, examples in zip(sides, samples):
        side.examples = tuple(examples)
    return tuple(sides)


def preview_workspace_query(tables, query, nrows, checkpoint=None):
    """Read the preview and, when supported, count matches over the full input tables."""
    with open_workspace_tables(tables, checkpoint) as connection:
        frame = read_workspace_result(connection, query, nrows)
        tokens = [token.group() for token in _TOKENS.finditer(query) if token.lastgroup != "ignored"]
        if not any(token.upper() == "JOIN" for token in tokens):
            return frame, (), False
        try:
            inputs = _parse_join(tokens, tables)
            return frame, _read_summary(connection, inputs), False
        except (UnsupportedJoin, sqlite3.Error):
            if checkpoint is not None:
                checkpoint()
            return frame, (), True
