import json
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

    def save_template(self, name, mode, targets, operation, workbook_name="", engine_id=""):
        templates = self.list_templates()
        templates = [item for item in templates if item.get("name") != name]
        templates.append({
            "name": name,
            "engine_id": engine_id,
            "mode": mode,
            "targets": targets,
            "operation": operation,
            "workbook_name": workbook_name,
        })
        self.path.write_text(json.dumps(templates, indent=2), encoding="utf-8")

    def delete_template(self, name):
        templates = [item for item in self.list_templates() if item.get("name") != name]
        self.path.write_text(json.dumps(templates, indent=2), encoding="utf-8")
