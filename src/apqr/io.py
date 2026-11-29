"""Read batch data from CSV / Excel and build specs, so non-programmers can use plain Excel files."""
from __future__ import annotations

import math
from pathlib import Path
from typing import BinaryIO, Union

import pandas as pd

from .stats import Spec

DATA_SHEET = "Data"
SPECS_SHEET = "Specs"
SPEC_COLUMNS = ["parameter", "lsl", "usl", "unit"]

Source = Union[str, Path, BinaryIO]


def _name(source: Source) -> str:
    return str(getattr(source, "name", source)).lower()


def read_batches(source: Source) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Return (data, specs_table). `specs_table` is None unless an Excel file has a 'Specs' sheet."""
    if _name(source).endswith((".xlsx", ".xlsm")):
        xl = pd.ExcelFile(source)
        sheets = {s.lower(): s for s in xl.sheet_names}
        data = xl.parse(sheets.get(DATA_SHEET.lower(), xl.sheet_names[0]))
        specs = xl.parse(sheets[SPECS_SHEET.lower()]) if SPECS_SHEET.lower() in sheets else None
        return data, specs
    return pd.read_csv(source), None


def numeric_columns(df: pd.DataFrame, batch_col: str) -> list[str]:
    cols = []
    for c in df.columns:
        if c == batch_col:
            continue
        if pd.to_numeric(df[c], errors="coerce").notna().sum() >= 2 and not _is_date(df[c]):
            cols.append(c)
    return cols


def _is_date(s: pd.Series) -> bool:
    return pd.api.types.is_datetime64_any_dtype(s)


def blank_specs_table(df: pd.DataFrame, batch_col: str) -> pd.DataFrame:
    cols = numeric_columns(df, batch_col)
    return pd.DataFrame({"parameter": cols, "lsl": [None] * len(cols), "usl": [None] * len(cols), "unit": [""] * len(cols)})


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def specs_from_table(table: pd.DataFrame) -> dict[str, Spec]:
    """Build specs from a table with columns parameter, lsl, usl, unit. Rows with no limits are skipped."""
    table = table.rename(columns={c: str(c).strip().lower() for c in table.columns})
    missing = {"parameter", "lsl", "usl"} - set(table.columns)
    if missing:
        raise ValueError(f"Specs table is missing column(s): {', '.join(sorted(missing))}")
    specs = {}
    for _, row in table.iterrows():
        name = str(row["parameter"]).strip()
        lsl, usl = _num(row["lsl"]), _num(row["usl"])
        if not name or name == "nan" or (lsl is None and usl is None):
            continue
        unit = row.get("unit", "")
        unit = "" if unit is None or (isinstance(unit, float) and math.isnan(unit)) else str(unit)
        specs[name] = Spec(lsl=lsl, usl=usl, unit=unit)
    return specs


def write_template(path: Union[str, Path, BinaryIO]) -> None:
    """Write an Excel template with a 'Data' sheet and a 'Specs' sheet filled with an example."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = DATA_SHEET
    ws.append(["batch", "manufacturing_date", "assay", "dissolution_30min", "water_content", "hardness"])
    example = [
        ("B001", "2026-01-05", 100.2, 91, 2.07, 85.3),
        ("B002", "2026-01-14", 100.5, 91, 2.10, 83.2),
        ("B003", "2026-01-22", 99.8, 90, 2.15, 84.0),
        ("B004", "2026-02-03", 100.9, 92, 2.05, 86.1),
        ("B005", "2026-02-11", 100.1, 89, 2.20, 84.7),
        ("B006", "2026-02-20", 99.6, 91, 2.12, 85.0),
    ]
    for r in example:
        ws.append(r)
    ws2 = wb.create_sheet(SPECS_SHEET)
    ws2.append(SPEC_COLUMNS)
    ws2.append(["assay", 95, 105, "%"])
    ws2.append(["dissolution_30min", 80, None, "% (Q)"])
    ws2.append(["water_content", None, 3.5, "% w/w"])
    ws2.append(["hardness", 70, 100, "N"])
    for sheet in (ws, ws2):
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
        for i in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(i)].width = 20
    ws3 = wb.create_sheet("README")
    for line in [
        "How to use",
        "1. Data sheet: one row per batch, in manufacturing order. Keep the 'batch' column. One column per test.",
        "2. Specs sheet: one row per test. The 'parameter' name must match the column name in Data.",
        "   Fill lsl (lower limit) and/or usl (upper limit). Leave a cell empty if there is no such limit.",
        "3. Delete the example rows, paste your own results, save, and upload the file to the app.",
    ]:
        ws3.append([line])
    ws3.column_dimensions["A"].width = 110
    wb.save(path)
