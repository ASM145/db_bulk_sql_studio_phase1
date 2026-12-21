from dataclasses import dataclass
from typing import Optional
import psycopg
from psycopg.rows import dict_row


@dataclass
class ConnectionSettings:
    host: str
    port: int
    dbname: str
    user: str
    password: str
    sslmode: str = "prefer"
    connect_timeout: int = 8
    engine_id: str = "postgresql"


class DatabaseService:
    # Fixed metadata SQL only. No method accepts arbitrary SQL.
    SCHEMAS_SQL = """
        SELECT schema_name
        FROM information_schema.schemata
        WHERE schema_name NOT IN ('pg_catalog', 'information_schema')
          AND schema_name NOT LIKE 'pg_toast%%'
        ORDER BY schema_name;
    """

    TABLES_SQL = """
        SELECT table_name, table_type
        FROM information_schema.tables
        WHERE table_schema = %s
        ORDER BY table_type, table_name;
    """

    COLUMNS_SQL = """
        SELECT
            c.column_name,
            c.ordinal_position,
            c.data_type,
            c.udt_name,
            c.character_maximum_length,
            c.numeric_precision,
            c.numeric_scale,
            c.is_nullable,
            c.column_default,
            c.is_identity,
            c.is_generated,
            (pk.column_name IS NOT NULL) AS is_primary_key,
            pk.key_position AS primary_key_position
        FROM information_schema.columns c
        LEFT JOIN (
            SELECT kcu.table_schema, kcu.table_name, kcu.column_name,
                   kcu.ordinal_position AS key_position
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_catalog = kcu.constraint_catalog
             AND tc.constraint_schema = kcu.constraint_schema
             AND tc.constraint_name = kcu.constraint_name
             AND tc.table_schema = kcu.table_schema
             AND tc.table_name = kcu.table_name
            WHERE tc.constraint_type = 'PRIMARY KEY'
        ) pk
          ON pk.table_schema = c.table_schema
         AND pk.table_name = c.table_name
         AND pk.column_name = c.column_name
        WHERE c.table_schema = %s
          AND c.table_name = %s
        ORDER BY c.ordinal_position;
    """

    def __init__(self):
        self._conn: Optional[psycopg.Connection] = None

    def connect(self, settings: ConnectionSettings) -> dict:
        self.close()
        conn = psycopg.connect(
            host=settings.host.strip(),
            port=settings.port,
            dbname=settings.dbname.strip(),
            user=settings.user.strip(),
            password=settings.password,
            sslmode=settings.sslmode,
            connect_timeout=settings.connect_timeout,
            row_factory=dict_row,
            application_name="DB Bulk SQL Studio - metadata",
        )
        self._conn = conn
        try:
            return self._read_one("""
                SELECT current_database() AS database_name,
                       current_user AS database_user,
                       current_setting('server_version') AS server_version,
                       inet_server_addr()::text AS server_address,
                       inet_server_port() AS server_port
            """)
        except Exception:
            self.close()
            raise

    def _read_all(self, query: str, params: tuple = ()) -> list[dict]:
        if self._conn is None or self._conn.closed:
            raise RuntimeError("Not connected to PostgreSQL.")
        with self._conn.transaction():
            self._conn.execute("SET TRANSACTION READ ONLY")
            rows = self._conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def _read_one(self, query: str) -> dict:
        rows = self._read_all(query)
        return rows[0] if rows else {}

    def get_schemas(self) -> list[str]:
        return [r["schema_name"] for r in self._read_all(self.SCHEMAS_SQL)]

    def get_tables(self, schema: str) -> list[dict]:
        return self._read_all(self.TABLES_SQL, (schema,))

    def get_columns(self, schema: str, table: str) -> list[dict]:
        return self._read_all(self.COLUMNS_SQL, (schema, table))

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None
