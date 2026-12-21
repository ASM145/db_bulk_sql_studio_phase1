
from dataclasses import dataclass, field


@dataclass
class TargetTableMapping:

    schema: str
    table: str

    # Worksheet assigned to this target table.
    worksheet: str | None = None

    # Database column -> Excel column.
    column_map: dict[str, str] = field(default_factory=dict)
    key_columns: list[str] = field(default_factory=list)
    value_sources: dict[str, str] = field(default_factory=dict)
    sql_expressions: dict[str, str] = field(default_factory=dict)
    transformations: dict[str, str] = field(default_factory=dict)
    insert_column_map: dict[str, str] = field(default_factory=dict)
    standard_column_map: dict[str, str] = field(default_factory=dict)
    insert_mapping_active: bool = False
    insert_mapping_initialized: bool = False

    @property
    def target_key(self) -> str:
        return f"{self.schema}.{self.table}"
