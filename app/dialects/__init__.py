from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities
from app.dialects.db2 import Db2Dialect
from app.dialects.mariadb import MariaDBDialect
from app.dialects.mysql import MySQLDialect
from app.dialects.oracle import OracleDialect
from app.dialects.postgresql import PostgreSQLDialect
from app.dialects.redshift import RedshiftDialect
from app.dialects.registry import DialectRegistry
from app.dialects.snowflake import SnowflakeDialect
from app.dialects.sqlite import SQLiteDialect
from app.dialects.sqlserver import SQLServerDialect


def create_default_registry() -> DialectRegistry:
    registry = DialectRegistry()
    for dialect_cls in (
        PostgreSQLDialect,
        MySQLDialect,
        SQLServerDialect,
        OracleDialect,
        SQLiteDialect,
        MariaDBDialect,
        Db2Dialect,
        SnowflakeDialect,
        RedshiftDialect,
    ):
        registry.register(dialect_cls())
    return registry


default_registry = create_default_registry()


def get_dialect(engine_id: str) -> DatabaseDialect:
    return default_registry.get(engine_id)


__all__ = [
    "DatabaseDialect",
    "DialectCapabilities",
    "DialectRegistry",
    "PostgreSQLDialect",
    "MySQLDialect",
    "SQLServerDialect",
    "OracleDialect",
    "SQLiteDialect",
    "MariaDBDialect",
    "Db2Dialect",
    "SnowflakeDialect",
    "RedshiftDialect",
    "create_default_registry",
    "default_registry",
    "get_dialect",
]
