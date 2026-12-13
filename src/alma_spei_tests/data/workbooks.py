"""Read back the workbooks the app writes (report downloads), with the standard library.

Only what the checks need: sheet names and, for the first sheet, every cell's
text and its stored type (``s`` shared string, ``inlineStr``, ``str``, ``n``
number, ``b`` boolean). Formulas are reported so a test can say there are none.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_TEXT_TYPES = ("s", "inlineStr", "str")


@dataclass(frozen=True)
class Cell:
    value: str
    #: The cell's ``t`` attribute (``n`` when absent, as in the format).
    stored_as: str
    formula: str | None = None

    @property
    def is_text(self) -> bool:
        return self.stored_as in _TEXT_TYPES


@dataclass(frozen=True)
class Workbook:
    sheet_names: list[str]
    #: The first sheet, row by row; a missing cell is an empty number cell.
    rows: list[list[Cell]]

    def values(self) -> list[list[str]]:
        return [[cell.value for cell in row] for row in self.rows]


def read_workbook(content: bytes) -> Workbook:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = set(archive.namelist())
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        sheet_names = [
            sheet.get("name", "") for sheet in workbook.iterfind("m:sheets/m:sheet", _NS)
        ]
        shared = (
            _shared_strings(archive.read("xl/sharedStrings.xml"))
            if "xl/sharedStrings.xml" in names
            else []
        )
        sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    rows = [_row(row, shared) for row in sheet.iterfind("m:sheetData/m:row", _NS)]
    return Workbook(sheet_names, rows)


def _shared_strings(xml: bytes) -> list[str]:
    root = ElementTree.fromstring(xml)
    return ["".join(t.text or "" for t in item.iter(f"{{{_NS['m']}}}t")) for item in root]


def _row(row: ElementTree.Element, shared: list[str]) -> list[Cell]:
    cells: list[Cell] = []
    for element in row.iterfind("m:c", _NS):
        column = _column_index(element.get("r", ""))
        while column is not None and len(cells) < column:
            cells.append(Cell("", "n"))
        cells.append(_cell(element, shared))
    return cells


def _cell(element: ElementTree.Element, shared: list[str]) -> Cell:
    stored_as = element.get("t", "n")
    formula = element.findtext("m:f", namespaces=_NS)
    if stored_as == "inlineStr":
        value = "".join(t.text or "" for t in element.iter(f"{{{_NS['m']}}}t"))
    else:
        raw = element.findtext("m:v", default="", namespaces=_NS)
        value = shared[int(raw)] if stored_as == "s" and raw else raw
    return Cell(value, stored_as, formula)


def _column_index(reference: str) -> int | None:
    """``C7`` -> 2 (zero-based); ``None`` when the cell carries no reference."""
    match = re.match(r"([A-Z]+)", reference)
    if not match:
        return None
    index = 0
    for letter in match.group(1):
        index = index * 26 + (ord(letter) - ord("A") + 1)
    return index - 1
