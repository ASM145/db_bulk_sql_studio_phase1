
from app.mapping.mapping_models import TargetTableMapping


class MappingService:

    SEPARATE = "separate"
    SHARED = "shared"

    def __init__(self):

        self.mode = self.SEPARATE

        self.targets: dict[str, TargetTableMapping] = {}

        self.shared_worksheet = None

    def add_target(self, schema, table):

        target = TargetTableMapping(
            schema=schema,
            table=table
        )

        self.targets[target.target_key] = target

        if self.mode == self.SHARED:
            target.worksheet = self.shared_worksheet

        return target

    def remove_target(self, target_key):

        self.targets.pop(target_key, None)

    def set_mode(self, mode):

        if mode not in (self.SEPARATE, self.SHARED):
            raise ValueError("Invalid mapping mode.")

        self.mode = mode

        if mode == self.SHARED:
            for target in self.targets.values():
                target.worksheet = self.shared_worksheet

    def set_shared_worksheet(self, worksheet):

        self.shared_worksheet = worksheet

        for target in self.targets.values():
            target.worksheet = worksheet

    def set_worksheet(self, target_key, worksheet):

        if self.mode == self.SHARED:
            self.set_shared_worksheet(worksheet)
            return

        target = self.get_target(target_key)
        target.worksheet = worksheet

    def set_column_mapping(
        self,
        target_key,
        database_column,
        excel_column
    ):

        target = self.get_target(target_key)

        if excel_column:
            target.column_map[database_column] = excel_column
        else:
            target.column_map.pop(database_column, None)

    def set_insert_mapping_mode(self, target_key, enabled):
        """Keep INSERT header choices separate from the shared UPDATE/SELECT map."""
        target = self.get_target(target_key)
        enabled = bool(enabled)
        if target.insert_mapping_active == enabled:
            return
        if enabled:
            target.standard_column_map = dict(target.column_map)
            target.column_map = (
                dict(target.insert_column_map)
                if target.insert_mapping_initialized else {}
            )
            target.insert_mapping_active = True
        else:
            target.insert_column_map = dict(target.column_map)
            target.insert_mapping_initialized = True
            target.column_map = dict(target.standard_column_map)
            target.insert_mapping_active = False

    def clear_invalid_column_mappings(self, target_key, valid_headers):
        """Keep valid manual selections and report stale selections to the UI."""
        target = self.get_target(target_key)
        valid_headers = set(valid_headers)
        return [
            (column, source) for column, source in target.column_map.items()
            if source not in valid_headers
        ]

    def set_key_columns(self, target_key, key_columns):
        target = self.get_target(target_key)
        target.key_columns = list(dict.fromkeys(key_columns))

    def get_target(self, target_key):

        if target_key not in self.targets:
            raise KeyError(
                f"Target table not found: {target_key}"
            )

        return self.targets[target_key]

    def get_targets(self):

        return list(self.targets.values())

    def clear(self):

        self.targets.clear()
        self.shared_worksheet = None
        self.mode = self.SEPARATE

    def validate_mapping(
        self,
        target_key,
        excel_headers
    ):

        target = self.get_target(target_key)

        errors = []

        if not target.worksheet:
            errors.append("No worksheet selected.")

        if not target.column_map:
            errors.append("No columns mapped.")

        valid_headers = set(excel_headers)

        for database_column, excel_column in target.column_map.items():

            if excel_column not in valid_headers:

                errors.append(
                    f"Excel column '{excel_column}' "
                    f"does not exist."
                )

        return {
            "valid": len(errors) == 0,
            "errors": errors
        }
