"""Guarded workbook loading.

An .xlsx is a zip archive, so an attacker-supplied file can expand to far more
than its transfer size. Every limit is checked before any parsing work happens.
"""

import io
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import openpyxl

from app.core.exceptions import SpreadsheetParseError, UnsupportedFileTypeError

XLSX_CONTENT_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",  # some browsers omit the specific type
    }
)


class ZipGuardConfig:
    def __init__(
        self,
        max_entries: int,
        max_uncompressed_bytes: int,
        max_compression_ratio: int,
        max_rows: int,
        max_cols: int,
    ) -> None:
        self.max_entries = max_entries
        self.max_uncompressed_bytes = max_uncompressed_bytes
        self.max_compression_ratio = max_compression_ratio
        self.max_rows = max_rows
        self.max_cols = max_cols


def validate_filename(filename: str | None) -> None:
    if not filename or not filename.lower().endswith(".xlsx"):
        raise UnsupportedFileTypeError()


def validate_content_type(content_type: str | None) -> None:
    if content_type and content_type.split(";")[0].strip() not in XLSX_CONTENT_TYPES:
        raise UnsupportedFileTypeError()


def _inspect_archive(data: bytes, cfg: ZipGuardConfig) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SpreadsheetParseError() from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > cfg.max_entries:
            raise SpreadsheetParseError()

        total = 0
        for info in infos:
            if info.filename.startswith("xl/externalLinks/"):
                raise SpreadsheetParseError(
                    "The spreadsheet contains external links, which are not accepted."
                )
            total += info.file_size
            if total > cfg.max_uncompressed_bytes:
                raise SpreadsheetParseError()
            if info.compress_size > 0:
                ratio = info.file_size / info.compress_size
                if ratio > cfg.max_compression_ratio:
                    raise SpreadsheetParseError()


def sheet_names(data: bytes, cfg: ZipGuardConfig) -> list[str]:
    """The workbook's sheet names, after the zip guards pass.

    Lets the header-driven importer resolve which sheet to read when the sheet is
    named after the order number rather than a fixed label."""
    _inspect_archive(data, cfg)
    try:
        workbook = openpyxl.load_workbook(
            io.BytesIO(data), read_only=True, data_only=True, keep_links=False
        )
    except Exception as exc:
        raise SpreadsheetParseError() from exc
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


@contextmanager
def open_sheet(data: bytes, sheet_name: str, cfg: ZipGuardConfig) -> Iterator[Any]:
    """Yield a read-only worksheet after all guards pass."""
    _inspect_archive(data, cfg)

    try:
        workbook = openpyxl.load_workbook(
            io.BytesIO(data), read_only=True, data_only=True, keep_links=False
        )
    except Exception as exc:
        raise SpreadsheetParseError() from exc

    try:
        if sheet_name not in workbook.sheetnames:
            raise SpreadsheetParseError(
                f"The spreadsheet has no sheet named {sheet_name!r}. "
                f"Found: {', '.join(workbook.sheetnames)}."
            )
        worksheet = workbook[sheet_name]
        if (worksheet.max_row or 0) > cfg.max_rows:
            raise SpreadsheetParseError("The spreadsheet has more rows than the import allows.")
        if (worksheet.max_column or 0) > cfg.max_cols:
            raise SpreadsheetParseError("The spreadsheet has more columns than the import allows.")
        yield worksheet
    finally:
        workbook.close()
