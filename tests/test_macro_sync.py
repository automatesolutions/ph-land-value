"""RPPI workbook parsing, PXWeb monthly keys, and publication dates."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from pro.macro_sync import (
    _monthly_from_pxweb,
    _set_published,
    parse_rppi_rows,
    parse_rppi_workbook,
)


def _xlsx(path: Path, rows: list[list[str]]) -> Path:
    def col_letter(index: int) -> str:
        text = ""
        while index:
            index, rem = divmod(index - 1, 26)
            text = chr(65 + rem) + text
        return text

    sheet_rows = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, value in enumerate(row, start=1):
            ref = f"{col_letter(c_idx)}{r_idx}"
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="RPPI" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


RPPI_ROWS = [
    ["", "", "2025", "", "", "", "2026", "", ""],
    ["", "", "Q1", "Q2", "Q3", "Q4", "Q1", "Q2", "Q3"],
    ["NATIONAL CAPITAL REGION (NCR)"],
    ["Percent change (year-on-year)"],
    ["All types of housing unit", "", "13.9", "2.4", "2.3", "2.3", "3.5", "5.2", "7.1"],
    ["AREAS OUTSIDE NATIONAL CAPITAL REGION (AONCR)"],
    ["Percent change (year-on-year)"],
    ["All types of housing unit", "", "3.0", "11.5", "1.6", "1.0", "5.7", "-2.7", "6.9"],
]


def test_parse_rppi_rows_reads_ncr_and_aoncr():
    parsed = parse_rppi_rows(RPPI_ROWS)
    assert parsed["NCR"]["2026-Q3"] == 7.1
    assert parsed["AONCR"]["2026-Q2"] == -2.7
    assert parsed["NCR"]["2025-Q1"] == 13.9


def test_parse_rppi_workbook(tmp_path: Path):
    path = _xlsx(tmp_path / "rppi.xlsx", RPPI_ROWS)
    parsed = parse_rppi_workbook(path)
    assert parsed["NCR"]["2026-Q3"] == 7.1
    assert parsed["AONCR"]["2025-Q2"] == 11.5


def test_monthly_pxweb_maps_codes_and_skips_missing():
    meta = {
        "variables": [
            {"code": "Year", "values": ["7"], "valueTexts": ["2026"]},
            {"code": "Period", "values": ["0", "10", "11"], "valueTexts": ["Jan", "Nov", "Dec"]},
        ]
    }
    payload = {
        "columns": [{"code": "Year"}, {"code": "Period"}],
        "data": [
            {"key": ["7", "0"], "values": ["2.0"]},
            {"key": ["7", "10"], "values": ["7.4"]},
            {"key": ["7", "11"], "values": [".."]},
        ],
    }
    monthly = _monthly_from_pxweb(payload, meta)
    assert monthly == {"2026-01": 2.0, "2026-11": 7.4}


def test_publication_date_keeps_source_date():
    sample = {"publications": {"cpi": {"published": "2026-12-04"}}}
    _set_published(sample, "cpi", "2026-12-04", "2026-11")
    _set_published(sample, "cpi", None, "2026-11")
    assert sample["publications"]["cpi"]["published"] == "2026-12-04"
    assert sample["publications"]["cpi"]["period"] == "2026-11"
