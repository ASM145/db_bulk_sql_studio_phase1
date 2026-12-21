import inspect
from dataclasses import dataclass, field

from app.query.options import GenerationOptions, ValidationPolicy
from app.query.query_validator import QueryValidator
from app.query.sql_generator import SqlGenerator
from app.query.sql_parser import validate_generated_sql


@dataclass
class GenerationInput:
    target: object
    rows: list[dict]
    headers: list[str] = field(default_factory=list)
    formula_warnings: list[str] = field(default_factory=list)
    loader: object = None

    def load(self, cancelled=None):
        if not self.loader:
            return self
        parameters = inspect.signature(self.loader).parameters
        if cancelled is not None and ("cancelled" in parameters or any(item.kind == inspect.Parameter.VAR_KEYWORD for item in parameters.values())):
            data = self.loader(cancelled=cancelled)
        else:
            data = self.loader()
        return GenerationInput(self.target, data["rows"], data.get("headers", []), data.get("formula_warnings", []))


@dataclass
class GenerationReport:
    operation: str
    engine_id: str
    risk: str = "LOW"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cell_problems: list[dict] = field(default_factory=list)
    cell_problem_total: int = 0
    row_count: int = 0
    individual_sql: str = ""
    bulk_sql: str = ""
    verification_sql: str = ""
    bulk_fallback_targets: list[str] = field(default_factory=list)
    cancelled: bool = False

    @property
    def valid(self):
        return not self.errors

    def diagnostics(self, include_values=False):
        lines = [f"Operation: {self.operation}", f"Risk: {self.risk}", f"Errors: {len(self.errors)}"]
        lines.extend(f"  {item}" for item in self.errors)
        lines.append(f"Warnings: {len(self.warnings)}")
        lines.extend(f"  {item}" for item in self.warnings)
        lines.append(f"Value problems: {self.cell_problem_total}")
        for item in self.cell_problems[:200]:
            location = f"{item['target']} | worksheet '{item['worksheet']}' data row {item['row']} | {item['column']} (Excel '{item['header']}')"
            if include_values:
                location += f": {item.get('value', '')}"
            lines.append(f"  {location} - {item['reason']}")
        return "\n".join(lines)

    def to_dict(self, include_values=False):
        problems = []
        for item in self.cell_problems:
            problem = dict(item)
            if not include_values:
                problem.pop("value", None)
            problems.append(problem)
        return {
            "operation": self.operation, "engine_id": self.engine_id, "valid": self.valid, "cancelled": self.cancelled,
            "risk": self.risk, "row_count": self.row_count, "errors": self.errors,
            "warnings": self.warnings, "cell_problem_total": self.cell_problem_total,
            "cell_problems": problems, "bulk_fallback_targets": self.bulk_fallback_targets,
        }


class GenerationService:
    """Shared by the desktop and CLI. It validates and generates SQL without executing it."""

    def __init__(self, dialect):
        self.validator = QueryValidator(dialect)
        self.generator = SqlGenerator(dialect)
        self.engine_id = self.generator.dialect.engine_id

    @staticmethod
    def _batch_header(index, start, end, total):
        return f"-- Batch {index} (source rows {start}-{end} of {total})"

    def generate(self, operation, inputs, *, environment="DEV", expected_rows=None, policy=None, options=None, progress=None, cancelled=None):
        operation = str(operation).upper()
        if operation not in ("SELECT", "INSERT", "UPDATE", "DELETE", "UPSERT"):
            raise ValueError(f"Unsupported SQL operation: {operation}")
        options = options or GenerationOptions()
        policy = policy or ValidationPolicy()
        report = GenerationReport(operation, self.engine_id)
        individual_parts, bulk_parts, verification_parts = [], [], []
        loaded_inputs = []
        for item in inputs:
            if cancelled and cancelled():
                report.cancelled = True
                report.errors.append("Generation cancelled.")
                report.risk = "HIGH"
                return report
            try:
                if operation == "INSERT" and getattr(item.target, "insert_mode", "VALUES") == "SELECT":
                    loaded_inputs.append(GenerationInput(item.target, [], item.headers))
                else:
                    loaded_inputs.append(item.load(cancelled))
                if cancelled and cancelled():
                    report.cancelled = True
                    report.errors.append("Generation cancelled.")
                    report.risk = "HIGH"
                    return report
            except Exception as exc:
                if cancelled and cancelled():
                    report.cancelled = True
                    report.errors.append("Generation cancelled.")
                else:
                    report.errors.append(f"{item.target.target_key}: {exc}")
                report.risk = "HIGH"
        if report.errors:
            return report
        inputs = loaded_inputs
        total = max(1, sum(len(item.rows) for item in inputs))
        completed = 0
        if progress:
            progress(0, total)
        if not inputs:
            report.errors.append("At least one target table is required.")
            report.risk = "HIGH"
            return report
        for item in inputs:
            if cancelled and cancelled():
                report.cancelled = True
                report.errors.append("Generation cancelled.")
                report.risk = "HIGH"
                break
            target = item.target
            if not target.worksheet:
                report.errors.append(f"{target.target_key}: No worksheet selected.")
                report.risk = "HIGH"
                continue
            try:
                if item.formula_warnings:
                    examples = "; ".join(item.formula_warnings[:3])
                    remainder = len(item.formula_warnings) - 3
                    suffix = f"; and {remainder} more" if remainder > 0 else ""
                    report.errors.append(f"{target.target_key}: generation blocked because Excel formula results are missing. Open the workbook in Excel, recalculate it, save it, and reload it. {examples}{suffix}")
                    report.risk = "HIGH"
                    continue
                result = self.validator.validate(operation, target, item.rows, target.key_columns, excel_headers=item.headers, expected_rows=expected_rows, target_env=environment, policy=policy)
                report.errors.extend(f"{target.target_key}: {error}" for error in result["errors"])
                report.warnings.extend(f"{target.target_key}: {warning}" for warning in result["warnings"])
                report.cell_problem_total += result.get("cell_problem_total", 0)
                report.cell_problems.extend({**problem, "target": target.target_key, "worksheet": target.worksheet} for problem in result.get("cell_problems", []))
                if result["risk"] == "HIGH":
                    report.risk = "HIGH"
                elif result["risk"] == "MEDIUM" and report.risk != "HIGH":
                    report.risk = "MEDIUM"
                if not result["valid"]:
                    continue
                single_statement = operation == "INSERT" and target.insert_mode == "SELECT"
                size = options.batch_size if options.batch_size and not single_statement else len(item.rows) or 1
                for offset in range(0, max(len(item.rows), 1) if single_statement else len(item.rows), size):
                    if cancelled and cancelled():
                        report.cancelled = True
                        report.errors.append("Generation cancelled.")
                        report.risk = "HIGH"
                        break
                    batch = item.rows[offset:offset + size]
                    individual, bulk = self.generator.generate(operation, target, batch, target.key_columns, include_preview=not options.separate_verification)
                    if options.check_syntax:
                        for variant, sql in (("individual", individual), ("bulk", bulk)):
                            if not sql:
                                continue
                            try:
                                validate_generated_sql(sql, self.generator.dialect)
                            except ValueError as exc:
                                message = f"{target.target_key}: static syntax check for {variant} SQL: {exc}"
                                (report.errors if policy.is_strict(environment) else report.warnings).append(message)
                    heading = f"-- {target.target_key} - {operation}"
                    if options.batch_size and not single_statement:
                        heading += f"\n{self._batch_header(offset // size + 1, offset + 1, min(offset + size, len(item.rows)), len(item.rows))}"
                    if operation in ("UPDATE", "DELETE"):
                        preview = self.generator.verification_sql(target, batch, target.key_columns)
                        if options.separate_verification and preview:
                            verification_parts.append(f"{heading} (verification)\n{preview}")
                        elif preview and not options.separate_verification:
                            individual = f"-- Verification SELECT preview (same WHERE condition)\n{preview}\n\n{individual}"
                    individual_parts.append(f"{heading}\n{individual}")
                    if bulk:
                        bulk_parts.append(f"{heading} (bulk)\n{bulk}")
                    elif operation == "UPDATE":
                        fallback = f"-- Bulk UPDATE is unavailable for SQL expressions or NULL value sources; using individual statements.\n{individual}"
                        bulk_parts.append(f"{heading} (bulk fallback)\n{fallback}")
                        if target.target_key not in report.bulk_fallback_targets:
                            report.bulk_fallback_targets.append(target.target_key)
                            report.warnings.append(f"{target.target_key}: Bulk UPDATE unavailable for SQL expressions or NULL value sources; individual statements will be used for bulk export.")
                    elif individual:
                        bulk_parts.append(f"{heading} (individual fallback)\n{individual}")
                    completed += len(batch)
                    if progress:
                        progress(completed, total)
                if report.cancelled:
                    break
                report.row_count += len(item.rows)
            except Exception as exc:
                report.errors.append(f"{target.target_key}: {exc}")
                report.risk = "HIGH"
        if progress and not report.cancelled:
            progress(total, total)
        if report.errors:
            report.risk = "HIGH"
        else:
            header = f"-- Generated by DB Bulk SQL Studio V2.0 ({self.generator.dialect.display_name})\n-- IMPORTANT: This application did not execute this SQL.\n\n"
            report.individual_sql = header + "\n\n".join(individual_parts)
            report.bulk_sql = header + "\n\n".join(bulk_parts) if bulk_parts else ""
            if verification_parts:
                report.verification_sql = "-- Verification SELECT statements only; this application did not execute SQL.\n\n" + "\n\n".join(verification_parts) + "\n"
        return report
