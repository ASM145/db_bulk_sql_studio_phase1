import unittest

from app.mapping.mapping_service import MappingService


class MappingServiceTests(unittest.TestCase):
    def test_insert_mapping_is_separate_and_restored_on_operation_switch(self):
        service = MappingService()
        target = service.add_target("public", "items")
        service.set_column_mapping(target.target_key, "id", "Record ID")
        service.set_column_mapping(target.target_key, "name", "Item Name")

        service.set_insert_mapping_mode(target.target_key, True)
        self.assertEqual(target.column_map, {})
        service.set_column_mapping(target.target_key, "name", "name")

        service.set_insert_mapping_mode(target.target_key, False)
        self.assertEqual(target.column_map, {"id": "Record ID", "name": "Item Name"})
        service.set_column_mapping(target.target_key, "id", "Updated Record ID")

        service.set_insert_mapping_mode(target.target_key, True)
        self.assertEqual(target.column_map, {"name": "name"})
        service.set_insert_mapping_mode(target.target_key, False)
        self.assertEqual(target.column_map["id"], "Updated Record ID")


if __name__ == "__main__":
    unittest.main()
