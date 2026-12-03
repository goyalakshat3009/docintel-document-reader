import pytest

from app import rag
from tests.helpers import make_pdf, upload

PAGES = [f"filler page number {i} about sorting arrays and lists" for i in range(1, 21)]
PAGES[11] = "the zebra migration route crosses the river in march"  # page 12


@pytest.fixture
def library(client, new_user):
    """A user with one 20-page document, and another user with a similar one."""
    user_id, headers = new_user()
    doc_id = upload(client, headers, "book.pdf", make_pdf(*PAGES)).json()["doc_id"]
    other_id, other_headers = new_user()
    upload(client, other_headers, "secret.pdf", make_pdf("zebra secret belonging to someone else"))
    return {"user_id": user_id, "doc_id": doc_id, "other_id": other_id}


@pytest.mark.parametrize("mode", ["vector", "bm25", "hybrid"])
def test_the_right_page_is_found(library, mode):
    hits = rag.search_chunks(library["user_id"], "zebra migration route", mode=mode)
    assert hits and "page 12" in [h["location"] for h in hits[:3]]


def test_bm25_ranks_the_exact_keyword_first(library):
    hits = rag.search_chunks(library["user_id"], "zebra", mode="bm25")
    assert hits[0]["location"] == "page 12"


@pytest.mark.parametrize("mode", ["vector", "bm25", "hybrid"])
def test_a_user_never_gets_another_users_chunks(library, mode):
    mine = rag.search_chunks(library["user_id"], "zebra secret", mode=mode)
    theirs = rag.search_chunks(library["other_id"], "zebra secret", mode=mode)
    assert {h["filename"] for h in mine} == {"book.pdf"}
    assert {h["filename"] for h in theirs} == {"secret.pdf"}


def test_doc_id_filter_narrows_the_search(library):
    hits = rag.search_chunks(library["user_id"], "zebra", library["doc_id"])
    assert hits and {h["doc_id"] for h in hits} == {library["doc_id"]}
    # the other user does not own that document, so the filter finds nothing
    assert rag.search_chunks(library["other_id"], "zebra", library["doc_id"]) == []


def test_only_one_result_per_parent_block(library):
    hits = rag.search_chunks(library["user_id"], "filler page sorting arrays")
    parents = [h["parent_id"] for h in hits]
    assert len(parents) == len(set(parents))


def test_no_documents_gives_no_hits(new_user):
    user_id, _ = new_user()
    assert rag.search_chunks(user_id, "anything") == []
