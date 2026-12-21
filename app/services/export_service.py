from datetime import datetime
from pathlib import Path


class ExportService:
    @staticmethod
    def _comment(sql):
        return "\n".join("-- " + line if line else "--" for line in sql.splitlines())

    @staticmethod
    def transaction_wrapper(engine_id):
        if engine_id == "sqlserver":
            return "BEGIN TRANSACTION;", "COMMIT TRANSACTION;"
        if engine_id == "oracle":
            return "-- Oracle starts a transaction implicitly; COMMIT is explicit.", "COMMIT;"
        if engine_id == "db2":
            return "-- Db2 starts a transaction implicitly; COMMIT is explicit.", "COMMIT WORK;"
        if engine_id == "sqlite":
            return "BEGIN TRANSACTION;", "COMMIT;"
        return "BEGIN;", "COMMIT;"

    @staticmethod
    def rollback_command(engine_id):
        if engine_id == "sqlserver":
            return "ROLLBACK TRANSACTION;"
        if engine_id == "db2":
            return "ROLLBACK WORK;"
        return "ROLLBACK;"

    @staticmethod
    def rollback_plan(operation, targets, engine_id="", *, row_count=0):
        operation = str(operation).upper()
        if operation not in ("INSERT", "UPDATE", "DELETE", "UPSERT"):
            raise ValueError("Rollback guidance is only applicable to write operations.")
        lines = ["Rollback guidance only; this file contains no executable SQL.",
                 f"Operation: {operation} | Engine: {engine_id or 'unspecified'} | Targets: {', '.join(targets)} | Source rows: {row_count}",
                 "This application did not execute SQL and cannot reconstruct prior values from spreadsheet inputs alone.",
                 "Capture a database backup or a verified before-image, and confirm the expected affected row count before running writes.",
                 "If the write is inside an open transaction, review results before COMMIT. To cancel before COMMIT, use the command below.",
                 f"{ExportService.rollback_command(engine_id)}"]
        if operation == "INSERT":
            lines.append("After COMMIT: remove only rows proven to have been inserted by this run. Verify identifiers and uniqueness first.")
        elif operation in ("UPDATE", "DELETE"):
            lines.append("After COMMIT: restore prior values from a verified before-image or backup; do not infer old values from the spreadsheet.")
        else:
            lines.append("After COMMIT: an UPSERT may insert or update; use a before-image to distinguish inserted rows from updated rows.")
        lines.append("Run verification SELECTs separately and follow your database's recovery procedure; this guide is not an automatic rollback script.")
        return "\n".join("-- " + line for line in lines) + "\n"

    @staticmethod
    def build_sql(operation, targets, individual_sql, bulk_sql, engine_name="", *, engine_id="", variant="bulk", transaction=False):
        if variant not in ("bulk", "individual", "both"):
            raise ValueError("SQL variant must be bulk, individual, or both.")
        if not (individual_sql or bulk_sql):
            raise ValueError("Nothing to export; generate SQL first.")
        variants = {"individual": individual_sql.strip(), "bulk": bulk_sql.strip()}
        if variant == "bulk" and not variants["bulk"]:
            variant = "individual"
        if variant == "individual" and not variants["individual"]:
            raise ValueError("Individual SQL is not available; choose bulk.")
        if variant == "both" and not (variants["individual"] and variants["bulk"]):
            variant = "bulk" if variants["bulk"] else "individual"
        timestamp = datetime.now().isoformat(timespec="seconds")
        engine_line = f"-- Database Engine: {engine_name}\n" if engine_name else ""
        text = (
            "-- DB Bulk SQL Studio generated SQL\n"
            f"-- Generation date: {timestamp}\n"
            f"{engine_line}"
            f"-- Operation: {operation}\n"
            f"-- Targets: {', '.join(targets)}\n"
            "-- IMPORTANT: This application did not execute this SQL.\n"
            f"-- Active variant: {variant if variant != 'both' else 'bulk (individual is commented)'}\n"
        )
        if variant == "both":
            text += "\n-- BULK SQL (ACTIVE)\n" + variants["bulk"] + "\n\n-- INDIVIDUAL SQL (COMMENTED ALTERNATIVE; NOT EXECUTED)\n" + ExportService._comment(variants["individual"]) + "\n"
        else:
            text += f"\n-- {variant.upper()} SQL (ACTIVE)\n" + variants[variant] + "\n"
        if transaction and str(operation).upper() in ("INSERT", "UPDATE", "DELETE", "UPSERT"):
            opening, closing = ExportService.transaction_wrapper(engine_id)
            opening += "\n-- Review the results before COMMIT; to cancel, run: " + ExportService.rollback_command(engine_id)
            # Keep the commented alternative outside the transaction; it is never executable.
            if variant == "both":
                active, alternative = text.split("\n-- INDIVIDUAL SQL (COMMENTED ALTERNATIVE; NOT EXECUTED)\n", 1)
                text = active.rstrip() + "\n" + closing + "\n\n-- INDIVIDUAL SQL (COMMENTED ALTERNATIVE; NOT EXECUTED)\n" + alternative
                text = text.replace("\n-- BULK SQL (ACTIVE)\n", "\n-- BULK SQL (ACTIVE)\n" + opening + "\n", 1)
            else:
                marker = f"\n-- {variant.upper()} SQL (ACTIVE)\n"
                text = text.replace(marker, marker + opening + "\n", 1).rstrip() + "\n" + closing + "\n"
        return text

    @staticmethod
    def export_sql(path, operation, targets, individual_sql, bulk_sql, engine_name="", *, engine_id="", variant="bulk", transaction=False):
        output = Path(path)
        text = ExportService.build_sql(operation, targets, individual_sql, bulk_sql, engine_name, engine_id=engine_id, variant=variant, transaction=transaction)
        output.write_text(text, encoding="utf-8")
        return str(output)
