from __future__ import annotations

from app.dialects.base import DialectCapabilities
from app.dialects.mysql import MySQLDialect


class MariaDBDialect(MySQLDialect):
    engine_id = "mariadb"
    display_name = "MariaDB"
    default_port = 3306
    default_schema = ""
    supported_versions = "MariaDB 10.5+"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=True,
        returning_syntax="RETURNING * (INSERT/DELETE in MariaDB 10.5+)",
        supports_upsert=True,
        upsert_strategy="INSERT ... ON DUPLICATE KEY UPDATE ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE ... JOIN (SELECT ... UNION ALL SELECT ...)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=True,
        supports_offset_fetch=False,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=True,
        supports_json_type=True,
        supports_boolean_type=True,
        supports_uuid_type=True,
        supports_default_keyword=True,
        notes=(
            "Quote identifiers with backticks (`column_name`).",
            "RETURNING is supported for INSERT and DELETE in MariaDB 10.5+, not UPDATE.",
        ),
    )
