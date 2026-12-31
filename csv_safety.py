"""Keep spreadsheet formulas out of the CSV files people download.

Excel and Google Sheets run a cell that starts with =, +, -, @ (or a tab or line break
before them) as a formula. A teacher's note such as =HYPERLINK(...) would then run
on the computer of whoever opens the export. Exports put an apostrophe in front of
such cells, which spreadsheets show as plain text, and uploads take it off again, so
an exported file can be sent back through Upload CSV unchanged.
"""

from __future__ import annotations

import re

_TRIGGERS = ('=', '+', '-', '@', '\t', '\r')
_PLAIN_NUMBER = re.compile(r'^[+-]?\d+(?:[.,]\d+)?$')


def _needs_guard(text: str) -> bool:
    if not text or not text.startswith(_TRIGGERS):
        return False
    # Grades and counts such as -1 or +2 stay numbers.
    return not _PLAIN_NUMBER.match(text)


def escape_cell(value):
    """Value safe to put in a downloaded CSV cell."""
    if not isinstance(value, str) or not _needs_guard(value):
        return value
    return "'" + value


def escape_row(row: dict) -> dict:
    return {key: escape_cell(value) for key, value in row.items()}


def escape_rows(rows):
    return [escape_row(row) for row in rows or []]


def unescape_cell(value):
    """Undo escape_cell on an uploaded value; anything else is left as typed."""
    if isinstance(value, str) and value.startswith("'") and _needs_guard(value[1:]):
        return value[1:]
    return value


def unescape_rows(rows):
    return [
        {key: unescape_cell(value) for key, value in row.items()} if isinstance(row, dict) else row
        for row in rows or []
    ]
