from app.chunking import build_parents, chunk_sections, split_text
from app.parsing import Section


def test_short_text_stays_in_one_piece():
    assert split_text("hello world", 100, 10) == ["hello world"]


def test_long_text_is_cut_into_pieces_of_limited_size():
    text = "word " * 200
    pieces = split_text(text, 100, 0)
    assert len(pieces) > 1
    assert all(len(p) <= 100 for p in pieces)


def test_overlap_repeats_the_end_of_the_previous_piece():
    text = "".join(str(i % 10) for i in range(300))  # no spaces or sentences to cut at
    pieces = split_text(text, 100, 20)
    assert pieces[1].startswith(pieces[0][-20:])


def test_pieces_end_at_sentence_boundaries_when_possible():
    text = ("This is a sentence. " * 20).strip()
    pieces = split_text(text, 100, 0)
    assert all(p.endswith(".") for p in pieces)


def test_parents_group_neighbouring_sections():
    sections = [Section("a" * 400, f"page {i}") for i in range(1, 6)]
    parents = build_parents(sections, 1000)
    assert [len(p) for p in parents] == [2, 2, 1]


def test_every_child_knows_its_parent_and_location():
    sections = [Section("alpha " * 100, "page 1"), Section("beta " * 100, "page 2")]
    chunks = chunk_sections(sections, child_size=100, overlap=0, parent_size=1500)
    assert len(chunks) > 2
    assert {c.parent_number for c in chunks} == {0}  # all fit in one parent
    assert chunks[0].parent_pages == ["page 1", "page 2"]
    assert all(c.text in c.parent_text for c in chunks)
    assert chunks[0].location == "page 1" and chunks[-1].location == "page 2"


def test_empty_input_gives_no_chunks():
    assert chunk_sections([], 400, 60, 1200) == []
