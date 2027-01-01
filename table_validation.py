"""Safe inline-list validation support for the Tables workspace."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, get_column_letter, range_boundaries

from office_surgery import PARSER, S, _active_sheet


_CELL_RANGE = re.compile(
    r"\$?([A-Za-z]{1,3})\$?([1-9]\d*)(?::\$?([A-Za-z]{1,3})\$?([1-9]\d*))?\Z"
)


def normalize_range(reference: str) -> str:
    """Return one rectangular A1 reference in canonical form."""
    reference = reference.strip()
    if not _CELL_RANGE.fullmatch(reference):
        raise ValueError("Choose one rectangular cell range on the active sheet.")
    left, top, right, bottom = range_boundaries(reference)
    if right > 16384 or bottom > 1048576:
        raise ValueError("The target range is outside Excel worksheet bounds.")
    start = f"{get_column_letter(left)}{top}"
    end = f"{get_column_letter(right)}{bottom}"
    return start if start == end else f"{start}:{end}"


def parse_list_values(text: str) -> list[str]:
    values = text.splitlines()
    if not values or any(not value for value in values):
        raise ValueError("Enter one non-empty value per line; remove any blank lines.")
    if any("," in value or '"' in value for value in values):
        raise ValueError("Values cannot contain commas or double quotes in an Excel inline list.")
    formula = f'"{",".join(values)}"'
    if len(formula) > 255:
        raise ValueError("The complete inline list must be 255 characters or fewer for Excel.")
    return values


def inline_values(formula: str | None) -> list[str] | None:
    if not formula or len(formula) < 2 or formula[0] != '"' or formula[-1] != '"':
        return None
    values = formula[1:-1].split(",")
    if any(not value for value in values) or any('"' in value for value in values):
        return None
    return values


def _rule_ranges(rule: dict) -> list[str]:
    return str(rule.get("sqref", "")).split()


def _bounds(reference: str) -> tuple[int, int, int, int]:
    return range_boundaries(normalize_range(reference))


def _overlaps(first: str, second: str) -> bool:
    a_left, a_top, a_right, a_bottom = _bounds(first)
    b_left, b_top, b_right, b_bottom = _bounds(second)
    return a_left <= b_right and b_left <= a_right and a_top <= b_bottom and b_top <= a_bottom


def _supported_exact_rule(rule: dict, target: str) -> bool:
    refs = _rule_ranges(rule)
    return (
        len(refs) == 1
        and normalize_range(refs[0]) == target
        and rule.get("type") == "list"
        and inline_values(rule.get("formula1")) is not None
        and not rule.get("formula2")
        and not rule.get("operator")
        and str(rule.get("showDropDown", "")).casefold() not in {"1", "true"}
        and str(rule.get("errorStyle", "stop")).casefold() == "stop"
    )


def _matching_rule(rules: list[dict], target: str, *, removing: bool) -> int | None:
    overlaps = []
    exact = []
    for index, rule in enumerate(rules):
        refs = _rule_ranges(rule)
        if any(_overlaps(ref, target) for ref in refs):
            overlaps.append(index)
            if _supported_exact_rule(rule, target):
                exact.append(index)
    if len(overlaps) > 1 or (overlaps and (len(exact) != 1 or overlaps[0] != exact[0])):
        raise ValueError(
            f"{target} overlaps an existing validation rule that cannot be safely edited. "
            "Choose a non-overlapping range or the exact supported range."
        )
    if exact:
        return exact[0]
    if removing:
        raise ValueError(f"No supported dropdown list exists for {target}.")
    return None


def set_rule(rules: list[dict], target: str, values: list[str], allow_blank: bool) -> list[dict]:
    target = normalize_range(target)
    formula = f'"{",".join(values)}"'
    if len(formula) > 255 or not values or any(not value or "," in value or '"' in value for value in values):
        raise ValueError("The list values cannot be represented as an Excel inline list.")
    replacement = {
        "sqref": target,
        "type": "list",
        "formula1": formula,
        "allowBlank": "1" if allow_blank else "0",
        "showDropDown": "0",
        "errorStyle": "stop",
    }
    updated = list(rules)
    match = _matching_rule(updated, target, removing=False)
    if match is None:
        updated.append(replacement)
    else:
        updated[match] = replacement
    return updated


def remove_rule(rules: list[dict], target: str) -> list[dict]:
    target = normalize_range(target)
    updated = list(rules)
    match = _matching_rule(updated, target, removing=True)
    del updated[match]
    return updated


def list_rule_for_cell(rules: list[dict], address: str) -> dict | None:
    address = normalize_range(address)
    matches = []
    for rule in rules:
        refs = _rule_ranges(rule)
        if any(_overlaps(ref, address) for ref in refs):
            if len(refs) != 1 or not _supported_exact_rule(rule, normalize_range(refs[0])):
                return None
            matches.append(rule)
    return matches[0] if len(matches) == 1 else None


def validate_cell_value(rules: list[dict], address: str, value: str) -> tuple[bool, str | None]:
    rule = list_rule_for_cell(rules, address)
    if rule is None:
        return True, None
    values = inline_values(rule.get("formula1")) or []
    if value == "" and str(rule.get("allowBlank", "")).casefold() in {"1", "true"}:
        return True, None
    if value not in values:
        return False, f"Enter one of the allowed dropdown values: {', '.join(values)}."
    return True, None


def _rule_from_element(element) -> dict:
    rule = dict(element.attrib)
    formula = element.find(f"{{{S}}}formula1")
    formula2 = element.find(f"{{{S}}}formula2")
    rule["formula1"] = formula.text if formula is not None else None
    rule["formula2"] = formula2.text if formula2 is not None else None
    return rule


def _validation_rules(root) -> list[dict]:
    container = root.find(f"{{{S}}}dataValidations")
    return [_rule_from_element(element) for element in container] if container is not None else []


def load_validation_rules(path: Path) -> list[dict]:
    with ZipFile(path) as archive:
        sheet_path = _active_sheet(archive)
        root = etree.fromstring(archive.read(sheet_path), PARSER)
    return _validation_rules(root)


def _insert_validation_container(root, container) -> None:
    order = [
        "sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData",
        "sheetCalcPr", "sheetProtection", "protectedRanges", "scenarios", "autoFilter",
        "sortState", "dataConsolidate", "customSheetViews", "mergeCells", "phoneticPr",
        "conditionalFormatting", "dataValidations", "hyperlinks", "printOptions",
        "pageMargins", "pageSetup", "headerFooter", "rowBreaks", "colBreaks",
        "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing",
        "legacyDrawing", "legacyDrawingHF", "picture", "oleObjects", "controls",
        "webPublishItems", "tableParts", "extLst",
    ]
    rank = {name: index for index, name in enumerate(order)}
    position = rank["dataValidations"]
    following = next(
        (index for index, child in enumerate(root)
         if rank.get(etree.QName(child).localname, -1) > position),
        len(root),
    )
    root.insert(following, container)


def _extend_dimension_for_cells(root) -> None:
    dimension = root.find(f"{{{S}}}dimension")
    data = root.find(f"{{{S}}}sheetData")
    if dimension is None or data is None:
        return
    left, top, right, bottom = range_boundaries(dimension.get("ref", "A1"))
    for cell in data.iter(f"{{{S}}}c"):
        reference = cell.get("r")
        if not reference:
            continue
        column, row = coordinate_from_string(reference)
        column = column_index_from_string(column)
        left, top = min(left, column), min(top, row)
        right, bottom = max(right, column), max(bottom, row)
    first = f"{get_column_letter(left)}{top}"
    last = f"{get_column_letter(right)}{bottom}"
    dimension.set("ref", first if first == last else f"{first}:{last}")


def patch_validation(path: Path, target: str, action: str, values: list[str] | None = None,
                     allow_blank: bool = False) -> None:
    """Patch only active-sheet dataValidations, retaining other XLSX package parts."""
    target = normalize_range(target)
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or any(name.startswith("_xmlsignatures/") for name in names):
            raise ValueError("Duplicate package parts or signed workbooks cannot be edited safely.")
        sheet_path = _active_sheet(archive)
        root = etree.fromstring(archive.read(sheet_path), PARSER)
        rules = _validation_rules(root)
        if action == "set":
            if values is None:
                raise ValueError("A dropdown list needs at least one value.")
            set_rule(rules, target, values, allow_blank)
        elif action == "remove":
            remove_rule(rules, target)
        else:
            raise ValueError("Unknown dropdown-list operation.")

        container = root.find(f"{{{S}}}dataValidations")
        if container is None and action == "set":
            container = etree.Element(f"{{{S}}}dataValidations")
            _insert_validation_container(root, container)
        if container is not None:
            existing = list(container)
            if action == "set":
                replaced_ref = next(
                    (index for index, rule in enumerate(rules)
                     if _supported_exact_rule(rule, target)),
                    None,
                )
                if replaced_ref is not None:
                    container.remove(existing[replaced_ref])
                validation = etree.Element(
                    f"{{{S}}}dataValidation",
                    type="list",
                    allowBlank="1" if allow_blank else "0",
                    showDropDown="0",
                    showErrorMessage="1",
                    errorStyle="stop",
                    errorTitle="Invalid value",
                    error="Choose a value from the dropdown list.",
                )
                etree.SubElement(validation, f"{{{S}}}formula1").text = f'"{",".join(values)}"'
                validation.set("sqref", target)
                container.append(validation)
            else:
                match = _matching_rule(rules, target, removing=True)
                container.remove(existing[match])
            if len(container):
                container.set("count", str(len(container)))
            else:
                root.remove(container)

        _extend_dimension_for_cells(root)
        replacement = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
        with tempfile.NamedTemporaryFile(dir=Path(path).parent, suffix=".xlsx", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with ZipFile(temporary, "w") as output:
                for info in archive.infolist():
                    output.writestr(
                        info,
                        replacement if info.filename == sheet_path else archive.read(info.filename),
                    )
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
