"""Turn an uploaded file into plain text 'sections'.

A section = one PDF page, one Word paragraph block, or one spreadsheet sheet.
We keep the location (page / sheet) so answers can cite it later.
"""
import io
import re
from collections import Counter
from dataclasses import dataclass

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader


@dataclass
class Section:
    text: str
    location: str  # e.g. "page 3" or "sheet Sales"


EDGE_LINES = 2  # headers and footers sit in the first or last few lines


def _line_key(line: str) -> str:
    """Ignore digits and spaces, so "2Name 2" and "3Name 3" count as the same line."""
    return re.sub(r"[\d\s]+", "", line)


def _is_edge(index: int, total: int) -> bool:
    return index < EDGE_LINES or index >= total - EDGE_LINES


def remove_repeated_lines(pages: list[str]) -> list[str]:
    """Drop header and footer lines that show up on most pages."""
    if len(pages) < 3:
        return pages  # too few pages to tell what is repeated

    split = [page.splitlines() for page in pages]
    seen_on = Counter()
    for lines in split:
        # a set, so one page can only count a line once
        seen_on.update({_line_key(l) for i, l in enumerate(lines) if _is_edge(i, len(lines))})

    needed = max(3, int(len(pages) * 0.6))
    repeated = {key for key, count in seen_on.items() if count >= needed}

    cleaned = []
    for lines in split:
        kept = [
            line
            for i, line in enumerate(lines)
            if not (_is_edge(i, len(lines)) and _line_key(line) in repeated)
        ]
        text = "\n".join(kept).strip()
        # if nothing would be left, it wasn't a header: keep the page as it was
        cleaned.append(text or "\n".join(lines))
    return cleaned


def parse_pdf(data: bytes) -> list[Section]:
    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    return [
        Section(text, f"page {i}")
        for i, text in enumerate(remove_repeated_lines(pages), start=1)
        if text
    ]


def parse_docx(data: bytes) -> list[Section]:
    doc = Document(io.BytesIO(data))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    # Word has no real pages, so group paragraphs into blocks of 10
    sections = []
    for i in range(0, len(paragraphs), 10):
        block = "\n".join(paragraphs[i : i + 10])
        sections.append(Section(block, f"paragraphs {i + 1}-{i + len(paragraphs[i:i + 10])}"))
    return sections


def parse_xlsx(data: bytes) -> list[Section]:
    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    sections = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            sections.append(Section("\n".join(rows), f"sheet {ws.title}"))
    return sections


PARSERS = {".pdf": parse_pdf, ".docx": parse_docx, ".xlsx": parse_xlsx}


def parse_file(filename: str, data: bytes) -> list[Section]:
    ext = "." + filename.lower().rsplit(".", 1)[-1]
    if ext not in PARSERS:
        raise ValueError(f"Unsupported file type: {ext}")
    return PARSERS[ext](data)
