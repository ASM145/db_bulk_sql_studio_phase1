from dataclasses import dataclass, field
from typing import Any


@dataclass
class QueryTarget:
    schema: str
    table: str
    columns: list[dict] = field(default_factory=list)
    worksheet: str | None = None
    column_map: dict[str, str] = field(default_factory=dict)
    key_columns: list[str] = field(default_factory=list)
    value_sources: dict[str, str] = field(default_factory=dict)
    sql_expressions: dict[str, str] = field(default_factory=dict)
    insert_mode: str = "VALUES"
    insert_select_sql: str = ""
    unique_constraints: list[list[str]] = field(default_factory=list)
    constraint_metadata_known: bool | None = None
    transformations: dict[str, str] = field(default_factory=dict)

    @property
    def target_key(self) -> str:
        return f"{self.schema}.{self.table}" if self.schema else self.table


@dataclass
class GenerationResult:
    operation: str
    target: str
    individual_sql: str = ""
    bulk_sql: str = ""
    row_count: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
