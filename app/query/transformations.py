from datetime import date, datetime
from decimal import Decimal, InvalidOperation


TRANSFORMATIONS = ("none", "trim", "upper", "lower", "date", "number", "blank_to_null")


def transform_value(value, transformation):
    if transformation in (None, "", "none"):
        return value
    if transformation not in TRANSFORMATIONS:
        raise ValueError(f"Unknown transformation '{transformation}'.")
    if value is None:
        return None
    if transformation == "blank_to_null":
        return None if isinstance(value, str) and not value.strip() else value
    if transformation == "trim":
        return value.strip() if isinstance(value, str) else value
    if transformation == "upper":
        return value.upper() if isinstance(value, str) else value
    if transformation == "lower":
        return value.lower() if isinstance(value, str) else value
    if transformation == "date":
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value).strip()[:10])
        except ValueError as exc:
            raise ValueError("date transformation requires YYYY-MM-DD") from exc
    if transformation == "number":
        if isinstance(value, bool):
            raise ValueError("boolean cannot be converted to a number")
        try:
            number = Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise ValueError("number transformation requires a numeric value") from exc
        if not number.is_finite():
            raise ValueError("number transformation requires a finite value")
        return number
    return value


def transform_rows(target, rows):
    transformations = getattr(target, "transformations", {}) or {}
    if not transformations:
        return rows
    result = []
    for index, row in enumerate(rows, start=1):
        copied = dict(row)
        for column, transformation in transformations.items():
            header = (target.column_map or {}).get(column)
            if not header or header not in copied or transformation in (None, "", "none"):
                continue
            try:
                copied[header] = transform_value(copied[header], transformation)
            except ValueError as exc:
                raise ValueError(f"Data row {index}, column '{column}' (Excel '{header}'): {exc}") from exc
        result.append(copied)
    return result
