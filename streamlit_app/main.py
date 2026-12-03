"""Streamlit front end for the document assistant.

It uses the same search and answer code as the FastAPI app, but calls it directly,
so it runs on Streamlit Community Cloud without a separate API server.
Run it from the project folder:  streamlit run streamlit_app/main.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # lets us import the `app` package

import streamlit as st
from pydantic import ValidationError
from qdrant_client.http.exceptions import UnexpectedResponse

st.set_page_config(page_title="Document Intelligence", page_icon="📄", layout="wide")

try:
    from app import cache, rag, users, vectorstore
    from app.config import settings
    from app.credentials import RegisterRequest, hash_password, verify_password
    from app.ingest import IngestError, ingest_file
except ValidationError as e:
    # a missing or invalid setting; show only the names, never the values
    names = ", ".join(str(err["loc"][0]).upper() for err in e.errors())
    st.error(f"The app is not set up yet. Fix these settings in Secrets: {names}")
    st.stop()


@st.cache_resource
def start_backend() -> bool:
    """Runs once per server start: creates the Qdrant collection and the users table."""
    vectorstore.init_collection()
    users.init_db()
    return True


try:
    start_backend()
except Exception as e:
    # the real reason is usually inside the error (wrong host, port blocked, bad key); it holds no secrets
    cause = e.__cause__ or e.__context__ or e
    st.error(
        f"Could not reach Qdrant ({type(e).__name__}). Check QDRANT_URL and QDRANT_API_KEY in Secrets."
    )
    st.code(f"{type(cause).__name__}: {str(cause)[:300]}\nURL used: {settings.qdrant_url}")
    st.stop()

ss = st.session_state
ss.setdefault("user", None)
ss.setdefault("messages", [])
ss.setdefault("notices", [])
ss.setdefault("upload_round", 0)  # changing the key empties the file box
ss.setdefault("confirm_delete", None)


# ---------- accounts ----------
def sign_in(email: str, password: str) -> bool:
    row = users.find_by_email(email.strip().lower())
    if not row or not verify_password(password, row["password_hash"]):
        return False
    ss.user = {"id": row["id"], "email": row["email"]}
    return True


def register(email: str, password: str) -> str | None:
    """Returns an error message, or None when the account was created."""
    try:
        RegisterRequest(email=email.strip(), password=password)
    except ValidationError:
        return "Enter a valid email and a password of 8 to 72 characters."
    if not users.create_user(email.strip().lower(), hash_password(password)):
        return "That email is already registered."
    return None


def sign_out() -> None:
    for key in ("user", "messages", "notices", "confirm_delete"):
        ss.pop(key, None)
    st.rerun()


if not ss.user:
    st.title("📄 Document Intelligence")
    st.caption("Chat with your own PDF, Word and Excel files. Answers cite the page they came from.")
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        sign_in_tab, register_tab = st.tabs(["Sign in", "Create account"])
        with sign_in_tab, st.form("sign_in"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", use_container_width=True):
                if sign_in(email, password):
                    st.rerun()
                st.error("Wrong email or password.")
        with register_tab, st.form("register"):
            email = st.text_input("Email", key="reg_email")
            password = st.text_input("Password (at least 8 characters)", type="password", key="reg_pw")
            if st.form_submit_button("Create account", use_container_width=True):
                problem = register(email, password)
                if problem:
                    st.error(problem)
                elif sign_in(email, password):
                    st.rerun()
    st.stop()


# ---------- signed in ----------
user = ss.user


def read_event(raw: str):
    """The answer stream sends text like 'event: token' and 'data: "hello"'."""
    name_line, data_line = raw.strip().split("\n")[:2]
    return name_line.removeprefix("event: "), json.loads(data_line.removeprefix("data: "))


def show_sources(sources: list[dict]) -> None:
    for s in sources:
        with st.expander(f"[{s['id']}] {s['filename']} · {s['location']}"):
            st.write(s.get("snippet", ""))


with st.sidebar:
    st.markdown(f"**{user['email']}**")
    if st.button("Sign out"):
        sign_out()

    st.subheader("Upload")
    files = st.file_uploader(
        "PDF, Word or Excel", type=["pdf", "docx", "xlsx"], accept_multiple_files=True,
        key=f"upload_{ss.upload_round}", label_visibility="collapsed",
    )
    if st.button("Add to library", disabled=not files, use_container_width=True):
        ss.notices = []
        for f in files:
            with st.spinner(f"Reading {f.name}…"):
                try:
                    result = ingest_file(user["id"], f.name, f.getvalue())
                    ss.notices.append(("success", f"{f.name}: {result['chunks']} chunks added"))
                except IngestError as e:
                    ss.notices.append(("error", f"{f.name}: {e.message}"))
        ss.upload_round += 1
        st.rerun()
    for kind, text in ss.notices:
        (st.success if kind == "success" else st.error)(text)
    ss.notices = []  # show each message once

    st.subheader("Your documents")
    try:
        docs = vectorstore.list_documents(user["id"])
    except UnexpectedResponse as e:
        # Streamlit hides error text, so show what Qdrant said (it holds no secrets)
        st.error("Qdrant rejected the request:")
        st.code(f"{e.status_code}: {e.content.decode(errors='replace')[:400]}")
        st.stop()
    if not docs:
        st.caption("No documents yet.")
    for d in docs:
        name_col, button_col = st.columns([4, 1])
        name_col.write(f"{d['filename']}  \n:gray[{d['chunks']} chunks]")
        if button_col.button("✕", key=f"del_{d['doc_id']}", help="Delete this document"):
            ss.confirm_delete = d["doc_id"]
            st.rerun()
        if ss.confirm_delete == d["doc_id"]:
            st.warning(f"Delete {d['filename']}? This cannot be undone.")
            yes, no = st.columns(2)
            if yes.button("Delete", key=f"yes_{d['doc_id']}", type="primary"):
                vectorstore.delete_document(user["id"], d["doc_id"])
                cache.invalidate_user(user["id"])
                ss.confirm_delete = None
                st.rerun()
            if no.button("Keep", key=f"no_{d['doc_id']}"):
                ss.confirm_delete = None
                st.rerun()

    scope = st.selectbox(
        "Search in", [None] + [d["doc_id"] for d in docs],
        format_func=lambda doc_id: "All documents" if doc_id is None
        else next(d["filename"] for d in docs if d["doc_id"] == doc_id),
    )

st.title("📄 Document Intelligence")
if not ss.messages:
    st.info("Upload a file in the sidebar, then ask a question. Answers cite the page they came from.")

for message in ss.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        show_sources(message.get("sources", []))

question = st.chat_input("Ask a question about your documents")
if question:
    ss.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        found = {"sources": [], "error": None}

        def tokens():
            for raw in rag.stream_answer(user["id"], question, scope):
                name, data = read_event(raw)
                if name == "sources":
                    found["sources"] = data
                elif name == "token":
                    yield data
                elif name == "error":
                    found["error"] = data

        with st.spinner("Searching your documents…"):
            answer = st.write_stream(tokens())
        if found["error"]:
            st.error(found["error"])
        show_sources(found["sources"])
    ss.messages.append({"role": "assistant", "content": answer or "", "sources": found["sources"]})
