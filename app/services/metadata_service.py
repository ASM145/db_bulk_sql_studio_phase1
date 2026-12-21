"""Read-only metadata adapters. No adapter accepts arbitrary SQL."""

import sqlite3
import ssl
from pathlib import Path

from app.db_service import DatabaseService


LIVE_ENGINES = ("postgresql", "mysql", "mariadb", "sqlserver", "sqlite")


def _groups(rows):
    result = {}
    for row in rows:
        key = row.get("constraint_name") or row.get("index_name")
        column = row.get("column_name")
        if key and column:
            result.setdefault(key, []).append((int(row.get("position") or 0), column))
    return [[column for _, column in sorted(group)] for group in result.values()]


class PostgreSQLAdapter(DatabaseService):
    UNIQUE_SQL = """
        SELECT i.indexrelid::text AS constraint_name, a.attname AS column_name, x.ordinality AS position
        FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        JOIN LATERAL unnest(i.indkey) WITH ORDINALITY x(attnum, ordinality) ON true
        JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=x.attnum
        WHERE n.nspname=%s AND t.relname=%s AND i.indisunique AND NOT i.indisprimary
          AND i.indpred IS NULL AND i.indexprs IS NULL AND x.ordinality <= i.indnkeyatts
        ORDER BY i.indexrelid, x.ordinality
    """
    FOREIGN_SQL = """
        SELECT a.attname AS column_name, rn.nspname AS referenced_schema, rt.relname AS referenced_table,
               ra.attname AS referenced_column
        FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
        JOIN pg_class rt ON rt.oid=c.confrelid JOIN pg_namespace rn ON rn.oid=rt.relnamespace
        JOIN LATERAL unnest(c.conkey, c.confkey) WITH ORDINALITY x(attnum, refattnum, position) ON true
        JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=x.attnum
        JOIN pg_attribute ra ON ra.attrelid=rt.oid AND ra.attnum=x.refattnum
        WHERE c.contype='f' AND n.nspname=%s AND t.relname=%s ORDER BY c.oid, x.position
    """

    def get_unique_constraints(self, schema, table):
        return _groups(self._read_all(self.UNIQUE_SQL, (schema, table)))

    def get_foreign_keys(self, schema, table):
        return self._read_all(self.FOREIGN_SQL, (schema, table))


class MySQLAdapter:
    def __init__(self):
        self.conn = None

    def connect(self, settings):
        import pymysql
        kwargs = dict(host=settings.host.strip(), port=settings.port, user=settings.user.strip(), password=settings.password,
                      database=settings.dbname.strip(), connect_timeout=settings.connect_timeout, read_timeout=settings.connect_timeout,
                      charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor)
        if settings.sslmode in ("require", "verify-ca", "verify-full"):
            if settings.sslmode == "require":
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            else:
                context = ssl.create_default_context()
                context.check_hostname = settings.sslmode == "verify-full"
            kwargs["ssl"] = context
        self.conn = pymysql.connect(**kwargs)
        try:
            self._query("SET SESSION TRANSACTION READ ONLY")
            info = self._query("SELECT DATABASE() AS database_name, CURRENT_USER() AS database_user, VERSION() AS server_version")[0]
            return info
        except Exception:
            self.close()
            raise

    def _query(self, sql, params=()):
        with self.conn.cursor() as cursor:
            if params:
                cursor.execute(sql, params)
            else:
                cursor.execute(sql)
            return [dict(row) for row in cursor.fetchall()] if cursor.description else []

    def get_schemas(self):
        return [row["schema_name"] for row in self._query("SELECT SCHEMA_NAME AS schema_name FROM information_schema.schemata WHERE SCHEMA_NAME NOT IN ('information_schema','mysql','performance_schema','sys') ORDER BY SCHEMA_NAME")]

    def get_tables(self, schema):
        return self._query("SELECT TABLE_NAME AS table_name, TABLE_TYPE AS table_type FROM information_schema.tables WHERE TABLE_SCHEMA=%s ORDER BY TABLE_TYPE, TABLE_NAME", (schema,))

    def get_columns(self, schema, table):
        rows = self._query("""
            SELECT c.COLUMN_NAME AS column_name, c.ORDINAL_POSITION AS ordinal_position, c.DATA_TYPE AS data_type,
                   c.COLUMN_TYPE AS udt_name, c.CHARACTER_MAXIMUM_LENGTH AS character_maximum_length,
                   c.NUMERIC_PRECISION AS numeric_precision, c.NUMERIC_SCALE AS numeric_scale,
                   c.IS_NULLABLE AS is_nullable, c.COLUMN_DEFAULT AS column_default,
                   CASE WHEN c.EXTRA LIKE '%%auto_increment%%' THEN 'YES' ELSE 'NO' END AS is_identity,
                   CASE WHEN c.EXTRA LIKE '%%GENERATED%%' THEN 'ALWAYS' ELSE 'NEVER' END AS is_generated,
                   CASE WHEN c.COLUMN_KEY='PRI' THEN 1 ELSE 0 END AS is_primary_key,
                   (SELECT k.ORDINAL_POSITION FROM information_schema.key_column_usage k WHERE k.TABLE_SCHEMA=c.TABLE_SCHEMA
                     AND k.TABLE_NAME=c.TABLE_NAME AND k.COLUMN_NAME=c.COLUMN_NAME AND k.CONSTRAINT_NAME='PRIMARY') AS primary_key_position
            FROM information_schema.columns c WHERE c.TABLE_SCHEMA=%s AND c.TABLE_NAME=%s ORDER BY c.ORDINAL_POSITION
        """, (schema, table))
        for row in rows:
            row["is_primary_key"] = bool(row["is_primary_key"])
        return rows

    def get_unique_constraints(self, schema, table):
        return _groups(self._query("""
            SELECT s.INDEX_NAME AS constraint_name, s.COLUMN_NAME AS column_name, s.SEQ_IN_INDEX AS position
            FROM information_schema.statistics s WHERE s.TABLE_SCHEMA=%s AND s.TABLE_NAME=%s AND s.NON_UNIQUE=0
              AND s.INDEX_NAME <> 'PRIMARY' AND s.COLUMN_NAME IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM information_schema.statistics x WHERE x.TABLE_SCHEMA=s.TABLE_SCHEMA
                AND x.TABLE_NAME=s.TABLE_NAME AND x.INDEX_NAME=s.INDEX_NAME AND (x.COLUMN_NAME IS NULL OR x.SUB_PART IS NOT NULL))
            ORDER BY s.INDEX_NAME, s.SEQ_IN_INDEX
        """, (schema, table)))

    def get_foreign_keys(self, schema, table):
        return self._query("""
            SELECT COLUMN_NAME AS column_name, REFERENCED_TABLE_SCHEMA AS referenced_schema,
                   REFERENCED_TABLE_NAME AS referenced_table, REFERENCED_COLUMN_NAME AS referenced_column
            FROM information_schema.key_column_usage WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s
              AND REFERENCED_TABLE_NAME IS NOT NULL ORDER BY ORDINAL_POSITION
        """, (schema, table))

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None


class SQLServerAdapter:
    def __init__(self):
        self.conn = None

    def connect(self, settings):
        import pymssql
        self.conn = pymssql.connect(server=settings.host.strip(), port=settings.port, user=settings.user.strip(), password=settings.password,
                                    database=settings.dbname.strip(), timeout=settings.connect_timeout, login_timeout=settings.connect_timeout,
                                    as_dict=True, autocommit=True)
        try:
            return self._query("SELECT DB_NAME() AS database_name, SUSER_SNAME() AS database_user, CAST(SERVERPROPERTY('ProductVersion') AS VARCHAR(128)) AS server_version")[0]
        except Exception:
            self.close()
            raise

    def _query(self, sql, params=()):
        with self.conn.cursor() as cursor:
            if params:
                cursor.execute(sql, params)
            else:
                cursor.execute(sql)
            return [dict(row) for row in cursor.fetchall()] if cursor.description else []

    def get_schemas(self):
        return [row["schema_name"] for row in self._query("SELECT name AS schema_name FROM sys.schemas WHERE name NOT IN ('sys','INFORMATION_SCHEMA','guest') AND name NOT LIKE 'db[_]%' ORDER BY name")]

    def get_tables(self, schema):
        return self._query("""
            SELECT o.name AS table_name, CASE WHEN o.type='V' THEN 'VIEW' ELSE 'BASE TABLE' END AS table_type
            FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
            WHERE s.name=%s AND o.type IN ('U','V') ORDER BY table_type, table_name
        """, (schema,))

    def get_columns(self, schema, table):
        rows = self._query("""
            SELECT c.name AS column_name, c.column_id AS ordinal_position, TYPE_NAME(c.user_type_id) AS data_type,
                   TYPE_NAME(c.user_type_id) AS udt_name, CASE WHEN c.max_length < 0 THEN NULL
                     WHEN TYPE_NAME(c.user_type_id) IN ('nvarchar','nchar') THEN c.max_length/2 ELSE c.max_length END AS character_maximum_length,
                   c.precision AS numeric_precision, c.scale AS numeric_scale,
                   CASE WHEN c.is_nullable=1 THEN 'YES' ELSE 'NO' END AS is_nullable,
                   dc.definition AS column_default, CASE WHEN c.is_identity=1 THEN 'YES' ELSE 'NO' END AS is_identity,
                   CASE WHEN c.is_computed=1 THEN 'ALWAYS' ELSE 'NEVER' END AS is_generated,
                   CASE WHEN pk.column_id IS NULL THEN 0 ELSE 1 END AS is_primary_key, pk.key_ordinal AS primary_key_position
            FROM sys.columns c JOIN sys.objects o ON o.object_id=c.object_id JOIN sys.schemas s ON s.schema_id=o.schema_id
            LEFT JOIN sys.default_constraints dc ON dc.parent_object_id=c.object_id AND dc.parent_column_id=c.column_id
            OUTER APPLY (SELECT ic.column_id, ic.key_ordinal FROM sys.indexes i JOIN sys.index_columns ic
              ON ic.object_id=i.object_id AND ic.index_id=i.index_id WHERE i.object_id=c.object_id AND i.is_primary_key=1 AND ic.column_id=c.column_id) pk
            WHERE s.name=%s AND o.name=%s ORDER BY c.column_id
        """, (schema, table))
        for row in rows:
            row["is_primary_key"] = bool(row["is_primary_key"])
        return rows

    def get_unique_constraints(self, schema, table):
        return _groups(self._query("""
            SELECT i.name AS constraint_name, c.name AS column_name, ic.key_ordinal AS position
            FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
            JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
            JOIN sys.objects o ON o.object_id=i.object_id JOIN sys.schemas s ON s.schema_id=o.schema_id
            WHERE s.name=%s AND o.name=%s AND i.is_unique=1 AND i.is_primary_key=0 AND i.has_filter=0
              AND i.is_hypothetical=0 AND ic.key_ordinal>0 ORDER BY i.name, ic.key_ordinal
        """, (schema, table)))

    def get_foreign_keys(self, schema, table):
        return self._query("""
            SELECT c.name AS column_name, rs.name AS referenced_schema, rt.name AS referenced_table, rc.name AS referenced_column
            FROM sys.foreign_key_columns f JOIN sys.foreign_keys fk ON fk.object_id=f.constraint_object_id
            JOIN sys.objects t ON t.object_id=f.parent_object_id JOIN sys.schemas s ON s.schema_id=t.schema_id
            JOIN sys.columns c ON c.object_id=f.parent_object_id AND c.column_id=f.parent_column_id
            JOIN sys.objects rt ON rt.object_id=f.referenced_object_id JOIN sys.schemas rs ON rs.schema_id=rt.schema_id
            JOIN sys.columns rc ON rc.object_id=f.referenced_object_id AND rc.column_id=f.referenced_column_id
            WHERE s.name=%s AND t.name=%s ORDER BY f.constraint_column_id
        """, (schema, table))

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None


class SQLiteAdapter:
    def __init__(self):
        self.conn = None

    def connect(self, settings):
        path = settings.dbname.strip()
        if not path or path == ":memory:":
            raise ValueError("SQLite metadata requires an existing database file path.")
        file = Path(path).expanduser().resolve()
        if not file.is_file():
            raise ValueError(f"SQLite database file not found: {file}")
        self.conn = sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        return {"database_name": file.name, "database_user": "local", "server_version": sqlite3.sqlite_version}

    @staticmethod
    def _quote(identifier):
        return '"' + identifier.replace('"', '""') + '"'

    def _query(self, sql, params=()):
        return [dict(row) for row in self.conn.execute(sql, params)]

    def get_schemas(self):
        return ["main"]

    def get_tables(self, schema):
        return self._query("SELECT name AS table_name, CASE type WHEN 'view' THEN 'VIEW' ELSE 'BASE TABLE' END AS table_type FROM sqlite_schema WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY table_type, table_name")

    def get_columns(self, schema, table):
        rows = self._query(f"PRAGMA table_xinfo({self._quote(table)})")
        pk_count = sum(bool(row["pk"]) for row in rows)
        pk_index = any(index["origin"] == "pk" for index in self._query(f"PRAGMA index_list({self._quote(table)})"))
        return [{"column_name": row["name"], "ordinal_position": row["cid"] + 1, "data_type": row["type"] or "unknown",
                 "udt_name": row["type"] or "unknown", "is_nullable": "NO" if row["notnull"] or row["pk"] else "YES",
                 "column_default": row["dflt_value"], "is_primary_key": bool(row["pk"]), "primary_key_position": row["pk"] or None,
                 "is_identity": "YES" if pk_count == 1 and row["pk"] and (row["type"] or "").upper() == "INTEGER" and not pk_index else "NO",
                 "is_generated": "ALWAYS" if row.get("hidden") in (2, 3) else "NEVER", "character_maximum_length": None, "numeric_precision": None, "numeric_scale": None} for row in rows if row.get("hidden") != 1]

    def get_unique_constraints(self, schema, table):
        result = []
        for index in self._query(f"PRAGMA index_list({self._quote(table)})"):
            if not index["unique"] or index["origin"] == "pk" or index["partial"]:
                continue
            columns = self._query(f"PRAGMA index_info({self._quote(index['name'])})")
            names = [row["name"] for row in columns if row["name"]]
            if names and len(names) == len(columns):
                result.append(names)
        return result

    def get_foreign_keys(self, schema, table):
        return [{"column_name": row["from"], "referenced_schema": "main", "referenced_table": row["table"], "referenced_column": row["to"]} for row in self._query(f"PRAGMA foreign_key_list({self._quote(table)})")]

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None


class MetadataService:
    def __init__(self):
        self.engine_id = ""
        self.adapter = None

    @property
    def connected(self):
        return self.adapter is not None

    @property
    def _conn(self):
        return self if self.connected else None

    @property
    def closed(self):
        return not self.connected

    def connect(self, settings):
        engine = getattr(settings, "engine_id", "postgresql") or "postgresql"
        if engine not in LIVE_ENGINES:
            raise ValueError(f"Live metadata is not available for {engine}; import a schema file instead.")
        self.close()
        adapters = {"postgresql": PostgreSQLAdapter, "mysql": MySQLAdapter, "mariadb": MySQLAdapter, "sqlserver": SQLServerAdapter, "sqlite": SQLiteAdapter}
        adapter = adapters[engine]()
        info = adapter.connect(settings)
        self.adapter = adapter
        self.engine_id = engine
        return info

    def get_schemas(self):
        if not self.connected:
            raise RuntimeError("Not connected to a database.")
        return self.adapter.get_schemas()

    def get_tables(self, schema):
        if not self.connected:
            raise RuntimeError("Not connected to a database.")
        return self.adapter.get_tables(schema)

    def get_columns(self, schema, table):
        if not self.connected:
            raise RuntimeError("Not connected to a database.")
        return self.adapter.get_columns(schema, table)

    def get_unique_constraints(self, schema, table):
        if not self.connected:
            return []
        return self.adapter.get_unique_constraints(schema, table)

    def get_foreign_keys(self, schema, table):
        if not self.connected:
            return []
        return self.adapter.get_foreign_keys(schema, table)

    def close(self):
        if self.adapter:
            self.adapter.close()
        self.adapter = None
        self.engine_id = ""
