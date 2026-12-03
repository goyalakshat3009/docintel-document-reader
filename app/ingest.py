"""Turn an uploaded file into stored, searchable chunks."""
import hashlib
import uuid

from . import cache, vectorstore
from .chunking import chunk_sections
from .config import settings
from .embeddings import bm25_texts, embed_texts
from .parsing import parse_file


class IngestError(Exception):
    """The file cannot be added. status_code uses HTTP numbers, so the API can pass it on."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def ingest_file(user_id: str, filename: str, data: bytes) -> dict:
    # same bytes give the same hash, even if the file was renamed
    file_hash = hashlib.sha256(data).hexdigest()
    existing = vectorstore.find_by_hash(user_id, file_hash)
    if existing:
        raise IngestError(
            409, f"Already uploaded as '{existing['filename']}' (doc_id: {existing['doc_id']})"
        )

    try:
        sections = parse_file(filename, data)
    except ValueError as e:
        raise IngestError(400, str(e))

    chunks = chunk_sections(
        sections, settings.child_size, settings.chunk_overlap, settings.parent_size
    )
    if not chunks:
        raise IngestError(422, "No text found in file")

    texts = [c.text for c in chunks]
    vectors = embed_texts(texts)
    keywords = bm25_texts(texts)
    doc_id = str(uuid.uuid4())
    vectorstore.add_chunks(user_id, doc_id, filename, file_hash, chunks, vectors, keywords)
    # earlier answers may be missing this document, so make them unreachable
    cache.invalidate_user(user_id)
    return {"doc_id": doc_id, "filename": filename, "chunks": len(chunks)}
