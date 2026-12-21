import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.services.sql_reference_service import SqlReferenceService
from app.sql_reference_tab import QueryEditorDialog, SqlReferenceTab, get_category_palette


class SqlReferenceServiceTests(unittest.TestCase):
    def test_starts_empty_without_default_queries(self):
        with tempfile.TemporaryDirectory() as folder:
            service = SqlReferenceService(folder)
            self.assertEqual(service.list_queries(), [])
            self.assertEqual(service.categories(), [])

    def test_crud_pin_and_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            service = SqlReferenceService(folder)
            with self.assertRaises(ValueError):
                service.add_query("", "SELECT", "", "SELECT 1;")
            with self.assertRaises(ValueError):
                service.add_query("Check", "SELECT", "", "   ")

            q1 = service.add_query(
                "Morning Orders Check",
                "REPORTING",
                "Check pending orders",
                "SELECT count(*) FROM public.orders WHERE status = 'pending';",
                pinned=False,
            )
            q2 = service.add_query(
                "Reset Stuck Jobs",
                "MAINTENANCE",
                "Requeue stale jobs",
                "UPDATE public.jobs SET status = 'queued' WHERE status = 'stuck';",
                pinned=True,
            )

            listed = service.list_queries()
            self.assertEqual([item["id"] for item in listed], [q2["id"], q1["id"]])
            self.assertEqual(service.categories(), ["MAINTENANCE", "REPORTING"])

            updated = service.update_query(
                q1["id"],
                "Morning Orders Check v2",
                "SELECT",
                "Updated note",
                "SELECT id FROM public.orders WHERE status = 'pending';",
                pinned=True,
            )
            self.assertIsNotNone(updated)
            self.assertEqual(updated["title"], "Morning Orders Check v2")
            self.assertTrue(updated["pinned"])

            toggled = service.toggle_pin(q2["id"])
            self.assertFalse(toggled["pinned"])

            self.assertTrue(service.delete_query(q2["id"]))
            self.assertFalse(service.delete_query("nonexistent"))
            self.assertEqual(len(service.list_queries()), 1)


class SqlReferenceTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tab_starts_empty_and_supports_daily_queries_and_filters(self):
        with tempfile.TemporaryDirectory() as folder:
            tab = SqlReferenceTab(app_directory=folder)
            self.assertEqual(tab.objectName(), "SqlReferenceModule")
            self.assertTrue(tab.testAttribute(Qt.WidgetAttribute.WA_StyledBackground))
            self.assertIn("#SqlReferenceModule", tab.styleSheet())
            self.assertEqual(tab.query_list.count(), 0)
            self.assertEqual(tab.detail_stack.currentIndex(), 0)

            q1 = tab.service.add_query(
                "Daily Active Users",
                "SELECT",
                "Count active accounts",
                "SELECT count(*) FROM public.users WHERE active = TRUE;",
                pinned=True,
            )
            q2 = tab.service.add_query(
                "Archive Old Invoices",
                "UPDATE",
                "Mark old invoices archived",
                "UPDATE public.invoice SET archived = TRUE WHERE created_at < CURRENT_DATE - 90;",
                pinned=False,
            )
            tab.reload_queries(select_id=q1["id"])

            self.assertEqual(tab.query_list.count(), 2)
            self.assertEqual(tab.detail_stack.currentIndex(), 1)
            self.assertEqual(tab.detail_title.text(), "Daily Active Users")
            self.assertIn("SELECT count(*)", tab.sql_view.toPlainText())

            # Copy SQL updates clipboard
            tab.copy_sql()
            self.assertEqual(self.app.clipboard().text(), q1["sql"])

            # Filter by Daily pinned
            tab.set_category_filter("DAILY")
            self.assertEqual(tab.query_list.count(), 1)
            self.assertEqual(tab.current_query()["id"], q1["id"])

            # Filter by category UPDATE
            tab.set_category_filter("UPDATE")
            self.assertEqual(tab.query_list.count(), 1)
            self.assertEqual(tab.current_query()["id"], q2["id"])

            # Search text
            tab.set_category_filter("ALL")
            tab.search.setText("archived")
            self.assertEqual(tab.query_list.count(), 1)
            self.assertEqual(tab.current_query()["id"], q2["id"])

            # Duplicate and toggle pin
            tab.search.clear()
            tab.duplicate_selected_query()
            self.assertEqual(tab.query_list.count(), 3)
            self.assertTrue(tab.current_query()["title"].endswith("(Copy)"))

            tab.toggle_pin_selected()
            self.assertTrue(tab.current_query()["pinned"])

    def test_editor_dialog_and_palette_lookup(self):
        pal_select = get_category_palette("SELECT")
        pal_custom = get_category_palette("Payroll Reconciliation")
        self.assertEqual(pal_select["accent"], "#2563EB")
        self.assertIn("accent", pal_custom)

        dlg = QueryEditorDialog(query_data={
            "title": "Check Balance",
            "category": "RECONCILIATION",
            "description": "Daily ledger check",
            "sql": "SELECT sum(amount) FROM ledger;",
            "pinned": True,
        })
        dlg.show()
        vals = dlg.values()
        self.assertEqual(vals["title"], "Check Balance")
        self.assertEqual(vals["category"], "RECONCILIATION")
        self.assertTrue(vals["pinned"])
        self.assertGreater(dlg.category_input.count(), 0)
        self.assertGreaterEqual(dlg.category_input.lineEdit().contentsRect().height(), 14)
        dlg.close()


if __name__ == "__main__":
    unittest.main()
