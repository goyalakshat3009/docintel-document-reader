import pytest

from app.parsing import parse_file
from tests.helpers import make_docx, make_pdf, make_xlsx


def test_pdf_pages_keep_their_page_number():
    sections = parse_file("a.pdf", make_pdf("first page text", "second page text"))
    assert [s.location for s in sections] == ["page 1", "page 2"]
    assert "first page text" in sections[0].text


def test_docx_text_is_extracted():
    sections = parse_file("a.docx", make_docx("Hello from Word", "A second paragraph"))
    text = " ".join(s.text for s in sections)
    assert "Hello from Word" in text and "A second paragraph" in text


def test_xlsx_gives_one_section_per_sheet():
    data = make_xlsx({"Sales": [["Item", "Price"], ["Pen", 3]], "Empty": [], "Costs": [["Rent", 500]]})
    sections = parse_file("a.xlsx", data)
    assert [s.location for s in sections] == ["sheet Sales", "sheet Costs"]  # the empty sheet is skipped
    assert "Pen | 3" in sections[0].text


def test_file_extension_is_not_case_sensitive():
    assert parse_file("REPORT.PDF", make_pdf("some text"))


def test_unsupported_type_is_rejected():
    with pytest.raises(ValueError, match="Unsupported"):
        parse_file("notes.txt", b"hello")
