from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ColumnMetadata:
    column_name: str
    native_data_type: str = "unknown"
    normalized_data_type: str = "unknown"
    is_nullable: str = "YES"
    is_primary_key: bool = False
    primary_key_position: int | None = None
    is_unique: bool = False
    unique_constraint: str = ""
    unique_key_position: int | None = None
    foreign_key_info: str | None = None
    column_default: str | None = None
    is_identity: str = "NO"
    is_generated: str = "NEVER"
    ordinal_position: int = 1
    character_maximum_length: int | None = None
    numeric_precision: int | None = None
    numeric_scale: int | None = None
    metadata_source: str = "manual"
    is_verified: bool = False
    udt_name: str = ""

    def to_dict(self) -> dict:
        return {
            "column_name": self.column_name,
            "data_type": self.native_data_type,
            "native_data_type": self.native_data_type,
            "normalized_data_type": self.normalized_data_type,
            "udt_name": self.udt_name or self.native_data_type,
            "is_nullable": self.is_nullable,
            "is_primary_key": self.is_primary_key,
            "primary_key_position": self.primary_key_position,
            "is_unique": self.is_unique,
            "unique_constraint": self.unique_constraint,
            "unique_key_position": self.unique_key_position,
            "foreign_key_info": self.foreign_key_info,
            "column_default": self.column_default,
            "is_identity": self.is_identity,
            "is_generated": self.is_generated,
            "ordinal_position": self.ordinal_position,
            "character_maximum_length": self.character_maximum_length,
            "numeric_precision": self.numeric_precision,
            "numeric_scale": self.numeric_scale,
            "metadata_source": self.metadata_source,
            "is_verified": self.is_verified,
        }

    @classmethod
    def from_dict(cls, data: dict, metadata_source: str = "imported_live", is_verified: bool = True) -> "ColumnMetadata":
        native = str(data.get("native_data_type") or data.get("data_type") or "unknown").strip() or "unknown"
        return cls(
            column_name=str(data["column_name"]),
            native_data_type=native,
            normalized_data_type=str(data.get("normalized_data_type") or "unknown"),
            is_nullable=str(data.get("is_nullable") or "YES").upper(),
            is_primary_key=bool(data.get("is_primary_key", False)),
            primary_key_position=data.get("primary_key_position"),
            is_unique=bool(data.get("is_unique", False)),
            unique_constraint=str(data.get("unique_constraint") or ""),
            unique_key_position=data.get("unique_key_position"),
            foreign_key_info=data.get("foreign_key_info"),
            column_default=data.get("column_default"),
            is_identity="YES" if str(data.get("is_identity", "NO")).upper() in ("YES", "TRUE", "1") else "NO",
            is_generated=str(data.get("is_generated") or "NEVER").upper(),
            ordinal_position=int(data.get("ordinal_position") or 1),
            character_maximum_length=data.get("character_maximum_length"),
            numeric_precision=data.get("numeric_precision"),
            numeric_scale=data.get("numeric_scale"),
            metadata_source=str(data.get("metadata_source") or metadata_source),
            is_verified=bool(data.get("is_verified", is_verified)),
            udt_name=str(data.get("udt_name") or native),
        )


@dataclass
class TableMetadata:
    engine_id: str
    schema_name: str
    table_name: str
    table_type: str = "BASE TABLE"
    catalog: str = ""
    database_name: str = ""
    columns: list[ColumnMetadata] = field(default_factory=list)
    unique_constraints: list[list[str]] = field(default_factory=list)
    constraint_metadata_known: bool | None = None
    metadata_source: str = "manual"
    is_verified: bool = False

    @property
    def target_key(self) -> str:
        return f"{self.schema_name}.{self.table_name}" if self.schema_name else self.table_name


class SchemaCatalog:
    """Engine-isolated normalized schema metadata store."""

    def __init__(self, engine_id: str = ""):
        self.engine_id: str = (engine_id or "").strip().lower()
        self.tables: dict[str, TableMetadata] = {}

    def set_engine(self, engine_id: str, clear_on_change: bool = True) -> None:
        normalized = (engine_id or "").strip().lower()
        if self.engine_id and normalized != self.engine_id and self.tables:
            if clear_on_change:
                self.tables.clear()
            else:
                raise ValueError(
                    f"Cannot mix metadata from '{normalized}' into active '{self.engine_id}' catalog."
                )
        self.engine_id = normalized

    def add_table(self, table: TableMetadata) -> None:
        table_engine = (table.engine_id or "").strip().lower()
        if not table_engine:
            raise ValueError("Table metadata must specify an engine_id.")
        if self.engine_id and table_engine != self.engine_id:
            raise ValueError(
                f"Engine mismatch: cannot import '{table_engine}' metadata while '{self.engine_id}' is active."
            )
        self.engine_id = table_engine
        self.tables[table.target_key] = table

    def add_manual_table(self, engine_id: str, schema_name: str, table_name: str) -> TableMetadata:
        schema = (schema_name or "").strip() or "default"
        table = (table_name or "").strip()
        if not table:
            raise ValueError("Table name is required.")
        self.set_engine(engine_id, clear_on_change=False)
        key = f"{schema}.{table}"
        if key in self.tables:
            return self.tables[key]
        meta = TableMetadata(
            engine_id=self.engine_id,
            schema_name=schema,
            table_name=table,
            table_type="MANUAL",
            metadata_source="manual",
            is_verified=False,
        )
        self.tables[key] = meta
        return meta

    def add_manual_column(
        self,
        schema_name: str,
        table_name: str,
        column_name: str,
        native_data_type: str = "unknown",
        normalized_data_type: str = "unknown",
        is_nullable: str = "YES",
        is_primary_key: bool = False,
        column_default: str | None = None,
    ) -> ColumnMetadata:
        key = f"{schema_name}.{table_name}" if schema_name else table_name
        if key not in self.tables:
            raise KeyError(f"Table '{key}' not found in catalog.")
        table = self.tables[key]
        col_name = (column_name or "").strip()
        if not col_name:
            raise ValueError("Column name is required.")
        if any(c.column_name == col_name for c in table.columns):
            raise ValueError(f"Column '{col_name}' already exists in '{key}'.")
        col = ColumnMetadata(
            column_name=col_name,
            native_data_type=(native_data_type or "unknown").strip() or "unknown",
            normalized_data_type=normalized_data_type or "unknown",
            is_nullable="NO" if str(is_nullable).upper() == "NO" else "YES",
            is_primary_key=bool(is_primary_key),
            column_default=column_default,
            ordinal_position=len(table.columns) + 1,
            metadata_source="manual",
            is_verified=False,
        )
        table.columns.append(col)
        return col

    def get_schemas(self) -> list[str]:
        return sorted({t.schema_name for t in self.tables.values()})

    def get_tables(self, schema_name: str) -> list[dict]:
        return [
            {
                "table_name": t.table_name,
                "table_type": t.table_type,
                "metadata_source": t.metadata_source,
                "is_verified": t.is_verified,
            }
            for t in sorted(self.tables.values(), key=lambda x: x.table_name)
            if t.schema_name == schema_name
        ]

    def get_columns(self, schema_name: str, table_name: str) -> list[dict]:
        key = f"{schema_name}.{table_name}" if schema_name else table_name
        table = self.tables.get(key)
        if not table:
            return []
        return [c.to_dict() for c in sorted(table.columns, key=lambda x: x.ordinal_position)]

    def get_unique_constraints(self, schema_name: str, table_name: str) -> list[list[str]]:
        key = f"{schema_name}.{table_name}" if schema_name else table_name
        table = self.tables.get(key)
        if not table:
            return []
        result = [list(group) for group in table.unique_constraints if group]
        for column in table.columns:
            if column.is_unique and [column.column_name] not in result:
                result.append([column.column_name])
        return result

    def constraints_known(self, schema_name: str, table_name: str) -> bool | None:
        key = f"{schema_name}.{table_name}" if schema_name else table_name
        table = self.tables.get(key)
        return table.constraint_metadata_known if table else None

    def clear(self) -> None:
        self.tables.clear()
