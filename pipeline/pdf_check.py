"""Checks the total reported by the AI against the text layer of the PDF."""

import re
from decimal import Decimal
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

AMOUNT = re.compile(r"(?<![\d.,])-?\d+(?:,\d{3})*\.\d{2}(?![\d.,])")


def total_is_printed(pdf: bytes, total: Decimal) -> bool | None:
    """Return whether the total appears in the document, None if it has no text (a scan)."""
    try:
        text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    except PyPdfError:
        return None
    if not text.strip():
        return None
    return total in {Decimal(match.replace(",", "")) for match in AMOUNT.findall(text)}
