from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .models import EnrichedRow, MasterRow
from .schema import MASTER_COLUMNS
from .utils import ensure_parent


@dataclass(slots=True)
class SpreadsheetData:
    path: Path
    kind: str
    rows: list[MasterRow]
    fieldnames: list[str]


def load_master_spreadsheet(path: Path, worksheet_name: str | None = None) -> SpreadsheetData:
    """Load a CSV or XLSX master spreadsheet."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _load_csv(path)
    if suffix == ".xlsx":
        return _load_xlsx(path, worksheet_name)
    raise ValueError(f"Unsupported spreadsheet format: {path.suffix}")


def write_enriched_rows(
    spreadsheet: SpreadsheetData,
    enriched_rows: Iterable[EnrichedRow],
    output_path: Path | None = None,
    worksheet_name: str | None = None,
) -> Path:
    """Write enriched values back to the master spreadsheet format."""
    destination = output_path or spreadsheet.path
    ensure_parent(destination)
    updates = {item.row_index: item for item in enriched_rows}

    if spreadsheet.kind == "csv":
        rows = [dict(row.raw) for row in spreadsheet.rows]
        fieldnames = _combined_fieldnames(spreadsheet.fieldnames)
        for row_index, payload in updates.items():
            current = rows[row_index]
            current.update(payload.values)
            current["Human Review Recommended"] = "TRUE" if payload.human_review_recommended else "FALSE"
            current["Review Notes"] = " | ".join(payload.review_notes)
            current["Evidence File"] = str(payload.evidence_path)
        with destination.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, quoting=csv.QUOTE_ALL, lineterminator="\n")
            writer.writeheader()
            writer.writerows([{key: _normalize_csv_cell(value) for key, value in row.items()} for row in rows])
        return destination

    if spreadsheet.kind == "xlsx":
        _write_xlsx(spreadsheet.path, destination, updates, worksheet_name)
        return destination

    raise ValueError(f"Unsupported spreadsheet kind: {spreadsheet.kind}")


def _load_csv(path: Path) -> SpreadsheetData:
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows: list[MasterRow] = []
        for index, raw in enumerate(reader):
            normalized = {key: (value or "").strip() for key, value in raw.items()}
            rows.append(
                MasterRow(
                    row_index=index,
                    entity_name=normalized.get("LP Name", ""),
                    website=normalized.get("Domain", ""),
                    notes=normalized.get("Notes", ""),
                    raw=normalized,
                )
            )
    return SpreadsheetData(path=path, kind="csv", rows=rows, fieldnames=fieldnames)


def _load_xlsx(path: Path, worksheet_name: str | None) -> SpreadsheetData:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("openpyxl is required for XLSX input/output.") from exc

    workbook = load_workbook(filename=path)
    sheet = workbook[worksheet_name] if worksheet_name else workbook.active
    header_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True))
    fieldnames = [str(item or "").strip() for item in header_row]
    rows: list[MasterRow] = []
    for index, values in enumerate(sheet.iter_rows(min_row=2, values_only=True)):
        raw = {
            fieldnames[position]: str(values[position] or "").strip()
            for position in range(len(fieldnames))
        }
        rows.append(
            MasterRow(
                row_index=index,
                entity_name=raw.get("LP Name", ""),
                website=raw.get("Domain", ""),
                notes=raw.get("Notes", ""),
                raw=raw,
            )
        )
    return SpreadsheetData(path=path, kind="xlsx", rows=rows, fieldnames=fieldnames)


def _write_xlsx(
    original_path: Path,
    destination: Path,
    updates: dict[int, EnrichedRow],
    worksheet_name: str | None,
) -> None:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("openpyxl is required for XLSX input/output.") from exc

    workbook = load_workbook(filename=original_path)
    sheet = workbook[worksheet_name] if worksheet_name else workbook.active
    headers = [str(cell.value or "").strip() for cell in sheet[1]]
    for column_name in MASTER_COLUMNS:
        if column_name not in headers:
            headers.append(column_name)
            sheet.cell(row=1, column=len(headers), value=column_name)
    header_map = {name: position + 1 for position, name in enumerate(headers)}
    for row_index, update in updates.items():
        sheet_row = row_index + 2
        for key, value in update.values.items():
            sheet.cell(row=sheet_row, column=header_map[key], value=_normalize_csv_cell(value))
        sheet.cell(row=sheet_row, column=header_map["Human Review Recommended"], value="TRUE" if update.human_review_recommended else "FALSE")
        sheet.cell(row=sheet_row, column=header_map["Review Notes"], value=_normalize_csv_cell(" | ".join(update.review_notes)))
        sheet.cell(row=sheet_row, column=header_map["Evidence File"], value=str(update.evidence_path))
    workbook.save(destination)


def _combined_fieldnames(existing: list[str]) -> list[str]:
    ordered = list(existing)
    for field in MASTER_COLUMNS:
        if field not in ordered:
            ordered.append(field)
    return ordered


def _normalize_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    return text
