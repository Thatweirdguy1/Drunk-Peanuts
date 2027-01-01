"""Regression tests for Tables inline-list validation."""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QTableWidgetItem, QTableWidgetSelectionRange

from office_cells import paste_cells
from office_suite import Tables
from table_validation import (
    load_validation_rules, normalize_range, parse_list_values, remove_rule, set_rule,
)


class TableValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_dropdown_commands_are_workspace_actions(self):
        from desktop_workspaces import WorkspaceBridge

        window = Tables()
        bridge = WorkspaceBridge(None, window, "tables", None, None)
        bridge.timer.stop()
        labels = {action.text() for action in bridge.actions}
        self.assertTrue({"Set dropdown list", "Choose value", "Remove dropdown list"} <= labels)

    def test_inline_list_limits_and_safe_overlap(self):
        self.assertEqual(normalize_range("$a$1:$b$2"), "A1:B2")
        with self.assertRaisesRegex(ValueError, "non-empty"):
            parse_list_values("one\n\nthree")
        with self.assertRaisesRegex(ValueError, "commas or double quotes"):
            parse_list_values('one,two\nthree')
        with self.assertRaisesRegex(ValueError, "commas or double quotes"):
            parse_list_values('say "yes"')
        with self.assertRaisesRegex(ValueError, "255 characters"):
            parse_list_values("x" * 254)

        rules = set_rule([], "A1:A2", ["red", "blue"], False)
        with self.assertRaisesRegex(ValueError, "overlaps an existing"):
            set_rule(rules, "A2:A3", ["green"], False)
        self.assertEqual(rules[0]["sqref"], "A1:A2")
        self.assertEqual(remove_rule(rules, "A1:A2"), [])

    def _synthetic_workbook(self, path):
        book = Workbook()
        active = book.active
        active.title = "Data"
        active["A1"] = "original"
        active["B1"] = "=1+1"
        active["C1"] = "5"
        active["C1"].fill = PatternFill("solid", fgColor="FFFF00")
        existing = DataValidation(type="whole", operator="greaterThan", formula1="0")
        existing.add("D1:D2")
        active.add_data_validation(existing)
        other = book.create_sheet("Other")
        other["B2"] = "keep me"
        other_validation = DataValidation(type="list", formula1='"north,south"')
        other_validation.add("A1:A2")
        other.add_data_validation(other_validation)
        book.save(path)
        book.close()

    def test_rules_edit_save_reload_remove_and_preserve_workbook(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.xlsx"
            saved_path = root / "validated.xlsx"
            removed_path = root / "removed.xlsx"
            self._synthetic_workbook(source)

            editor = Tables()
            editor._read(source)
            editor._apply_dropdown_list("A1:A2", "red\nblue", False)
            editor.grid.item(0, 0).setText("red")
            self.assertEqual(editor.grid.item(0, 0).text(), "red")
            editor.grid.item(0, 0).setText("")
            self.assertEqual(editor.grid.item(0, 0).text(), "red")
            editor.grid.setItem(1, 0, QTableWidgetItem("bad"))
            self.assertEqual(editor.grid.item(1, 0).text(), "")
            editor.grid.setCurrentCell(1, 0)
            paste_cells(editor, "bad")
            self.assertEqual(editor.grid.item(1, 0).text(), "")
            editor.grid.item(1, 0).setText("blue")
            editor._apply_dropdown_list("C1:C2", "yes\nno", True)
            self.assertEqual(editor.grid.item(0, 2).text(), "5")
            editor.grid.setItem(1, 2, QTableWidgetItem("yes"))
            editor.grid.item(1, 2).setText("")
            self.assertEqual(editor.grid.item(1, 2).text(), "")
            with self.assertRaisesRegex(ValueError, "overlaps an existing"):
                editor._apply_dropdown_list("A2:A3", "green", False)

            editor._write(saved_path)
            self.assertEqual(load_validation_rules(saved_path)[0]["sqref"], "D1:D2")
            saved = load_workbook(saved_path, data_only=False)
            rules = {str(rule.sqref): rule for rule in saved["Data"].data_validations.dataValidation}
            self.assertEqual(rules["A1:A2"].type, "list")
            self.assertEqual(rules["A1:A2"].formula1, '"red,blue"')
            self.assertEqual(rules["A1:A2"].errorStyle, "stop")
            self.assertTrue(rules["A1:A2"].showErrorMessage)
            self.assertFalse(rules["A1:A2"].showDropDown)
            self.assertFalse(rules["A1:A2"].allow_blank)
            self.assertTrue(rules["C1:C2"].allow_blank)
            self.assertEqual(rules["D1:D2"].type, "whole")
            self.assertEqual(saved["Data"]["A2"].value, "blue")
            self.assertEqual(saved["Data"]["B1"].value, "=1+1")
            self.assertEqual(saved["Data"]["C1"].fill.fgColor.rgb, "00FFFF00")
            self.assertEqual(saved["Other"]["B2"].value, "keep me")
            self.assertEqual(
                next(iter(saved["Other"].data_validations.dataValidation)).formula1,
                '"north,south"',
            )
            saved.close()

            reloaded = Tables()
            reloaded._read(saved_path)
            self.assertIsNotNone(reloaded.grid.item(1, 0), repr(reloaded.original_rows))
            reloaded.grid.item(1, 0).setText("invalid")
            self.assertEqual(reloaded.grid.item(1, 0).text(), "blue")
            reloaded.grid.setRangeSelected(QTableWidgetSelectionRange(0, 0, 1, 0), True)
            reloaded.remove_dropdown_list()
            reloaded._write(removed_path)
            result = load_workbook(removed_path, data_only=False)
            remaining = {str(rule.sqref): rule for rule in result["Data"].data_validations.dataValidation}
            self.assertNotIn("A1:A2", remaining)
            self.assertIn("C1:C2", remaining)
            self.assertIn("D1:D2", remaining)
            self.assertEqual(result["Other"]["B2"].value, "keep me")
            result.close()


if __name__ == "__main__":
    unittest.main()
