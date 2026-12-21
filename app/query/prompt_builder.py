from __future__ import annotations

from dataclasses import dataclass, field
from app.dialects import DatabaseDialect, get_dialect


@dataclass
class PromptContext:
    engine_id: str
    db_version: str = ""
    operation: str = "UPDATE"
    target_environment: str = "DEV"
    expected_affected_rows: int | None = None
    task_instructions: str = ""
    set_details: str = ""
    where_conditions: str = ""
    additional_context: str = ""
    targets: list = field(default_factory=list)
    spreadsheet_summary: str = ""


class PromptBuilder:
    """Constructs deterministic, production-safe Codex/AI SQL prompts."""

    MANDATORY_SAFETY_RULES = (
        "1. Generate SQL ONLY for the selected database engine.",
        "2. Never mix SQL dialects.",
        "3. Never invent tables, columns, relationships, or data types.",
        "4. Prefer simple SQL (avoid unnecessary CTEs, temp tables, dynamic SQL, or stored procedures).",
        "5. Avoid unnecessary clarification questions.",
        "6. Ask one consolidated clarification only when essential information is genuinely missing.",
        "7. Never generate unrestricted UPDATE or DELETE without a restrictive WHERE condition.",
        "8. Preserve leading zeroes in string/code identifiers.",
        "9. Never execute SQL.",
        "10. Never connect to a database.",
    )

    @classmethod
    def build_prompt(cls, ctx: PromptContext) -> str:
        dialect: DatabaseDialect = get_dialect(ctx.engine_id)
        version_str = f" ({ctx.db_version.strip()})" if ctx.db_version.strip() else ""
        lines = [
            f"# DB Bulk SQL Studio — Codex SQL Task Prompt",
            "",
            "## Target Database Engine",
            f"- Engine: {dialect.display_name}{version_str}",
            f"- Target Environment: {ctx.target_environment or 'DEV'}",
            f"- SQL Operation: {ctx.operation}",
        ]
        if ctx.expected_affected_rows is not None and ctx.expected_affected_rows > 0:
            lines.append(f"- Expected Affected Rows: {ctx.expected_affected_rows}")

        lines.append("")
        lines.append("## Dialect Rules")
        for rule in dialect.prompt_rules():
            lines.append(f"- {rule}")

        lines.append("")
        lines.append("## Selected Tables & Schema Metadata")
        if not ctx.targets:
            lines.append("- No target tables selected.")
        else:
            for target in ctx.targets:
                target_name = dialect.quote_qualified_identifier(target.schema, target.table)
                lines.append(f"### {target.schema}.{target.table} (`{target_name}`)")
                if target.worksheet:
                    lines.append(f"- Worksheet: {target.worksheet}")
                if target.key_columns:
                    lines.append(f"- WHERE Key Columns: {', '.join(target.key_columns)}")
                if target.column_map:
                    mapped = ", ".join(f"{k} <- [{v}]" for k, v in target.column_map.items())
                    lines.append(f"- Mapped Columns: {mapped}")
                lines.append("- Columns:")
                for col in target.columns:
                    verified_tag = "verified" if col.get("is_verified", True) else "unverified/manual"
                    pk_tag = ", PK" if col.get("is_primary_key") else ""
                    null_tag = "NOT NULL" if col.get("is_nullable") == "NO" else "NULLABLE"
                    lines.append(
                        f"  - {col['column_name']}: {col.get('data_type', 'unknown')} "
                        f"({null_tag}{pk_tag}, {verified_tag})"
                    )

        if ctx.spreadsheet_summary:
            lines.extend(["", "## Spreadsheet / Input Data", ctx.spreadsheet_summary])
        if ctx.task_instructions.strip():
            lines.extend(["", "## Task Instructions", ctx.task_instructions.strip()])
        if ctx.set_details.strip():
            lines.extend(["", "## SET Details", ctx.set_details.strip()])
        if ctx.where_conditions.strip():
            lines.extend(["", "## WHERE Conditions", ctx.where_conditions.strip()])
        if ctx.additional_context.strip():
            lines.extend(["", "## Additional Context", ctx.additional_context.strip()])

        lines.extend(["", "## Mandatory Production Safety Rules"])
        lines.extend(cls.MANDATORY_SAFETY_RULES)
        return "\n".join(lines)
