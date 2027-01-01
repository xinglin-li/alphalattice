"""Small workbooks with the headings and counters the exchange publishes."""

from datetime import date
from pathlib import Path
from zipfile import ZipFile


def write_workbook(path: Path, day: date, *counters: tuple[str, int, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        (f"Updated as at {day:%d/%m/%Y}",),
        ("Stock Code", "Category", "Board Lot", "Subject to Stamp Duty", "Trading Currency"),
        *((symbol, "Equity", str(lot), duty, "HKD") for symbol, lot, duty in counters),
    ]
    sheet = "".join(
        "<row>"
        + "".join(
            f'<c r="{col}{number}" t="inlineStr"><is><t>{value}</t></is></c>'
            for col, value in zip("ABCDE", row, strict=False)
        )
        + "</row>"
        for number, row in enumerate(rows, 1)
    )
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with ZipFile(path, "w") as book:
        book.writestr("xl/sharedStrings.xml", "<sst/>")
        book.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{namespace}"><sheetData>{sheet}</sheetData></worksheet>',
        )
