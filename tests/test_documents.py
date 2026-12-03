from tests.helpers import make_docx, make_pdf, make_xlsx, upload


def test_upload_and_list(client, user):
    _, headers = user
    r = upload(client, headers, "notes.pdf", make_pdf("page one", "page two"))
    assert r.status_code == 200
    body = r.json()
    assert body["filename"] == "notes.pdf" and body["chunks"] >= 1

    listed = client.get("/documents", headers=headers).json()
    assert [d["doc_id"] for d in listed] == [body["doc_id"]]
    assert listed[0]["chunks"] == body["chunks"]


def test_all_three_file_types_can_be_uploaded(client, user):
    _, headers = user
    files = {
        "a.pdf": make_pdf("pdf text"),
        "b.docx": make_docx("word text"),
        "c.xlsx": make_xlsx({"Sheet1": [["excel", "text"]]}),
    }
    for name, data in files.items():
        assert upload(client, headers, name, data).status_code == 200, name
    assert len(client.get("/documents", headers=headers).json()) == 3


def test_same_file_twice_is_rejected_even_if_renamed(client, user):
    _, headers = user
    data = make_pdf("duplicate content")
    first = upload(client, headers, "original.pdf", data)
    second = upload(client, headers, "renamed.pdf", data)
    assert second.status_code == 409
    assert first.json()["doc_id"] in second.json()["detail"]


def test_two_users_can_upload_the_same_file(client, new_user):
    data = make_pdf("shared content")
    assert upload(client, new_user()[1], "a.pdf", data).status_code == 200
    assert upload(client, new_user()[1], "a.pdf", data).status_code == 200


def test_unsupported_file_type_gives_400(client, user):
    r = upload(client, user[1], "notes.txt", b"hello")
    assert r.status_code == 400


def test_file_without_text_gives_error(client, user):
    r = upload(client, user[1], "blank.docx", make_docx())
    assert r.status_code in (400, 422)


def test_users_only_see_their_own_documents(client, new_user):
    _, a = new_user()
    _, b = new_user()
    upload(client, a, "mine.pdf", make_pdf("private text of user a"))
    assert client.get("/documents", headers=b).json() == []


def test_delete_removes_the_document_and_its_search_results(client, user):
    from app import rag

    user_id, headers = user
    doc_id = upload(client, headers, "gone.pdf", make_pdf("unique platypus text")).json()["doc_id"]
    assert rag.search_chunks(user_id, "platypus")

    r = client.delete(f"/documents/{doc_id}", headers=headers)
    assert r.status_code == 200 and r.json()["chunks_deleted"] >= 1
    assert client.get("/documents", headers=headers).json() == []
    assert rag.search_chunks(user_id, "platypus") == []


def test_deleted_file_can_be_uploaded_again(client, user):
    _, headers = user
    data = make_pdf("upload me twice")
    doc_id = upload(client, headers, "a.pdf", data).json()["doc_id"]
    client.delete(f"/documents/{doc_id}", headers=headers)
    assert upload(client, headers, "a.pdf", data).status_code == 200


def test_delete_only_touches_the_chosen_document(client, user):
    _, headers = user
    first = upload(client, headers, "one.pdf", make_pdf("first document")).json()["doc_id"]
    second = upload(client, headers, "two.pdf", make_pdf("second document")).json()["doc_id"]
    client.delete(f"/documents/{first}", headers=headers)
    assert [d["doc_id"] for d in client.get("/documents", headers=headers).json()] == [second]


def test_unknown_document_gives_404(client, user):
    assert client.delete("/documents/does-not-exist", headers=user[1]).status_code == 404


def test_a_user_cannot_delete_someone_elses_document(client, new_user):
    _, owner = new_user()
    _, intruder = new_user()
    doc_id = upload(client, owner, "mine.pdf", make_pdf("private")).json()["doc_id"]
    assert client.delete(f"/documents/{doc_id}", headers=intruder).status_code == 404
    assert len(client.get("/documents", headers=owner).json()) == 1  # still there


def test_delete_needs_a_token(client):
    assert client.delete("/documents/anything").status_code == 401


def test_filter_fields_are_indexed(client):
    """Qdrant Cloud refuses to filter on a field that has no index."""
    from app import vectorstore
    from app.config import settings

    schema = vectorstore.client.get_collection(settings.collection).payload_schema
    for field in ("user_id", "doc_id", "file_hash"):
        assert field in schema, field


def test_indexes_are_added_to_a_collection_that_already_exists(client):
    """The cloud collection was created before the indexes existed."""
    from app import vectorstore
    from app.config import settings

    vectorstore.client.delete_payload_index(settings.collection, "user_id")
    assert "user_id" not in vectorstore.client.get_collection(settings.collection).payload_schema
    vectorstore.init_collection()
    assert "user_id" in vectorstore.client.get_collection(settings.collection).payload_schema
