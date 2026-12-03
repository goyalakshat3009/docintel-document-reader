import json

from tests.helpers import make_pdf, upload


def events(text: str) -> list[tuple[str, object]]:
    """Read a Server-Sent Events body into [(event name, data), ...]."""
    result = []
    for block in text.split("\n\n"):
        if block.strip():
            name, data = block.split("\n")[:2]
            result.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return result


def ask(client, headers, question="what is the golden rule", **extra):
    return client.post("/ask", json={"question": question, **extra}, headers=headers)


def test_answer_comes_with_sources(client, user, fake_groq):
    _, headers = user
    upload(client, headers, "rules.pdf", make_pdf("the golden rule is to document everything"))
    body = ask(client, headers).json()
    assert body["answer"].startswith("fake answer") and fake_groq.calls == 1
    assert body["sources"] and body["sources"][0]["filename"] == "rules.pdf"
    assert {"id", "filename", "location", "snippet"} <= set(body["sources"][0])


def test_without_documents_the_model_is_not_called(client, user, fake_groq):
    body = ask(client, user[1]).json()
    assert body["answer"] == "No documents uploaded yet."
    assert body["sources"] == [] and fake_groq.calls == 0


def test_unknown_doc_id_gives_a_clear_answer(client, user, fake_groq):
    _, headers = user
    upload(client, headers, "rules.pdf", make_pdf("the golden rule"))
    body = ask(client, headers, doc_id="does-not-exist").json()
    assert body["answer"] == "No document found with that doc_id." and fake_groq.calls == 0


def test_question_is_required(client, user):
    assert client.post("/ask", json={}, headers=user[1]).status_code == 422


def test_stream_sends_sources_then_tokens_then_done(client, user):
    _, headers = user
    upload(client, headers, "rules.pdf", make_pdf("the golden rule is to document everything"))
    r = client.post("/ask/stream", json={"question": "golden rule"}, headers=headers)
    assert r.headers["content-type"].startswith("text/event-stream")
    parsed = events(r.text)
    assert [name for name, _ in parsed] == ["sources", "token", "token", "token", "done"]
    assert parsed[0][1][0]["filename"] == "rules.pdf"
    assert "".join(data for name, data in parsed if name == "token") == "fake streamed answer"


def test_stream_reports_an_error_event_when_the_model_fails(client, user, monkeypatch):
    from app import rag

    def broken(messages):
        yield "partial "
        raise RuntimeError("model went away")

    monkeypatch.setattr(rag, "chat_stream", broken)
    _, headers = user
    upload(client, headers, "rules.pdf", make_pdf("the golden rule"))
    names = [n for n, _ in events(client.post("/ask/stream", json={"question": "golden"}, headers=headers).text)]
    assert names[-1] == "error" and "done" not in names


def test_web_page_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "Document Intelligence" in r.text


def test_health_check_needs_no_login(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
