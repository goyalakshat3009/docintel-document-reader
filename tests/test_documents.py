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
