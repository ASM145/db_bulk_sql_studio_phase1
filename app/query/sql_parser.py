"""Local, dialect-aware checks for user-supplied SQL; never connects to a database."""

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError


_DIALECTS = {
    "postgresql": "postgres", "mysql": "mysql", "mariadb": "mysql", "sqlserver": "tsql",
    "oracle": "oracle", "sqlite": "sqlite", "db2": None, "snowflake": "snowflake",
    "redshift": "redshift",
}


def _dialect(engine):
    return _DIALECTS.get(getattr(engine, "engine_id", engine), None)


def _reject_nested_mutation(tree):
    if any(isinstance(node, (exp.DDL, exp.DML, exp.Command, exp.Transaction)) for node in tree.walk()):
        raise ValueError("User SQL cannot contain data-changing commands or CTEs.")


def _projection_count(tree):
    if isinstance(tree, (exp.Union, exp.Intersect, exp.Except)):
        left = _projection_count(tree.this)
        right = _projection_count(tree.expression)
        if left != right:
            raise ValueError("Set-operation SELECT branches must return the same number of columns.")
        return left
    if isinstance(tree, exp.Subquery):
        return _projection_count(tree.this)
    return len(tree.expressions) if isinstance(tree, exp.Select) else 0


def parse_expression(value: str, engine=None):
    """Return a single expression, rejecting standalone commands and unparenthesized SELECTs."""
    text = (value or "").strip()
    if not text:
        raise ValueError("SQL expression is empty.")
    try:
        trees = parse(text, read=_dialect(engine))
    except SqlglotError as exc:
        raise ValueError(f"Invalid SQL expression: {str(exc).splitlines()[0]}") from exc
    if len(trees) != 1 or trees[0] is None:
        raise ValueError("SQL expressions must contain a single expression, not multiple statements.")
    tree = trees[0]
    if isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise ValueError("A SELECT used as a value must be enclosed in parentheses (scalar subquery).")
    if not isinstance(tree, exp.Expression) or isinstance(tree, (exp.DDL, exp.DML, exp.Command, exp.Block, exp.Transaction)):
        raise ValueError("Provide a value expression or parenthesized SELECT subquery, not a standalone SQL command.")
    _reject_nested_mutation(tree)
    if isinstance(tree, exp.Subquery):
        inner = tree.this
        if not inner:
            raise ValueError("SQL subquery is empty.")
        if isinstance(inner, (exp.Select, exp.Union, exp.Intersect, exp.Except)) and _projection_count(inner) != 1:
            raise ValueError("A scalar subquery must return exactly one column.")
    return tree


def parse_select(value: str, engine=None):
    """Parse a single SELECT and return its top-level projection count."""
    text = (value or "").strip()
    if not text:
        raise ValueError("INSERT INTO SELECT needs a SELECT statement.")
    try:
        trees = parse(text, read=_dialect(engine))
    except SqlglotError as exc:
        raise ValueError(f"Invalid SELECT statement: {str(exc).splitlines()[0]}") from exc
    if len(trees) != 1 or trees[0] is None:
        raise ValueError("INSERT INTO SELECT must contain a single SELECT statement.")
    tree = trees[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise ValueError("INSERT INTO SELECT mode requires a SELECT statement.")
    _reject_nested_mutation(tree)
    if tree.find(exp.Into):
        raise ValueError("SELECT INTO is not allowed in INSERT INTO SELECT; use a read-only source SELECT.")
    top = tree
    while isinstance(top, (exp.Union, exp.Intersect, exp.Except)):
        top = top.this
    if not isinstance(top, exp.Select):
        raise ValueError("INSERT INTO SELECT mode requires a SELECT statement.")
    if not top.args.get("from_") and not top.args.get("from") and not top.args.get("joins"):
        raise ValueError("SELECT statement must include a top-level FROM clause.")
    for branch in tree.find_all(exp.Select):
        if branch is top or branch.parent is tree or isinstance(branch.parent, (exp.Union, exp.Intersect, exp.Except)):
            if any(isinstance(item, exp.Star) or (isinstance(item, exp.Column) and isinstance(item.this, exp.Star)) for item in branch.expressions):
                raise ValueError("SELECT * is not allowed in INSERT INTO SELECT; list columns explicitly.")
    return _projection_count(tree)


def validate_generated_sql(sql: str, engine=None) -> None:
    """Optional static syntax check. Not all database-specific features are understood by the parser."""
    if not sql or not sql.strip():
        return
    try:
        parse(sql, read=_dialect(engine))
    except SqlglotError as exc:
        raise ValueError(f"Generated SQL did not parse: {str(exc).splitlines()[0]}") from exc
