import json
from datetime import datetime, timezone
from pathlib import Path


class TemplateService:
    def __init__(self, app_directory):
        self.path = Path(app_directory) / "task_templates.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def list_templates(self):
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def save_template(self, name, mode, targets, operation, workbook_name="", engine_id="", settings=None):
        templates = self.list_templates()
        existing = next((item for item in templates if item.get("name") == name), None)
        version = int(existing.get("version", 1)) + 1 if existing else 1
        history = list(existing.get("versions", [])) if existing else []
        if existing:
            snapshot = {key: value for key, value in existing.items() if key != "versions"}
            snapshot.setdefault("version", 1)
            history.insert(0, snapshot)
        templates = [item for item in templates if item.get("name") != name]
        record = {"name": name, "engine_id": engine_id, "mode": mode, "targets": targets, "operation": operation,
                  "workbook_name": workbook_name, "settings": settings or {}, "version": version,
                  "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "versions": history[:10]}
        templates.append(record)
        self.path.write_text(json.dumps(templates, indent=2), encoding="utf-8")
        return record

    @staticmethod
    def _validate(template):
        if not isinstance(template, dict) or not isinstance(template.get("name"), str) or not template["name"].strip() or not isinstance(template.get("targets"), list):
            raise ValueError("Template is missing its name or target mappings.")
        if not all(isinstance(item, dict) and isinstance(item.get("table"), str) and item["table"].strip() for item in template["targets"]):
            raise ValueError("Every template target must include a table name.")
        if not isinstance(template.get("settings", {}), dict):
            raise ValueError("Template settings must be an object.")
        for target in template["targets"]:
            for key in ("column_map", "insert_column_map", "standard_column_map", "value_sources", "sql_expressions", "transformations"):
                if key in target and not isinstance(target[key], dict):
                    raise ValueError(f"Template target field '{key}' must be an object.")
            if "key_columns" in target and (not isinstance(target["key_columns"], list) or not all(isinstance(item, str) for item in target["key_columns"])):
                raise ValueError("Template key_columns must be a list of column names.")

    def restore_version(self, name, version):
        templates = self.list_templates()
        current = next((item for item in templates if item.get("name") == name), None)
        if not current:
            raise ValueError(f"Template '{name}' was not found.")
        snapshot = next((item for item in current.get("versions", []) if item.get("version") == version), None)
        if not snapshot:
            raise ValueError(f"Version {version} was not found for '{name}'.")
        self._validate(snapshot)
        return self.save_template(name, snapshot.get("mode", "separate"), snapshot.get("targets", []), snapshot.get("operation", "UPDATE"),
                                  snapshot.get("workbook_name", ""), snapshot.get("engine_id", ""), snapshot.get("settings", {}))

    def export_template(self, name, path):
        template = next((item for item in self.list_templates() if item.get("name") == name), None)
        if not template:
            raise ValueError(f"Template '{name}' was not found.")
        payload = {"format": "db-bulk-sql-studio-template", "schema_version": 1, "template": template}
        Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def import_template(self, path):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("format") != "db-bulk-sql-studio-template" or payload.get("schema_version") != 1:
            raise ValueError("Not a supported DB Bulk SQL Studio template file.")
        template = payload.get("template")
        self._validate(template)
        if not isinstance(template.get("versions", []), list):
            raise ValueError("Template versions must be a list.")
        for snapshot in template.get("versions", []):
            self._validate(snapshot)
        templates = self.list_templates()
        name = str(template["name"])
        if any(item.get("name") == name for item in templates):
            suffix = 2
            while any(item.get("name") == f"{name} (imported {suffix})" for item in templates):
                suffix += 1
            name = f"{name} (imported {suffix})"
        template = {**template, "name": name}
        templates.append(template)
        self.path.write_text(json.dumps(templates, indent=2), encoding="utf-8")
        return name

    def delete_template(self, name):
        templates = [item for item in self.list_templates() if item.get("name") != name]
        self.path.write_text(json.dumps(templates, indent=2), encoding="utf-8")
