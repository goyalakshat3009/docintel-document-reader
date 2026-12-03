import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    Fusion,
    FusionQuery,
    MatchValue,
    Modifier,
    PayloadSchemaType,
    PointStruct,
    Prefetch,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

from .chunking import Chunk
from .config import settings

client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key)


def init_collection() -> None:
    existing = [c.name for c in client.get_collections().collections]
    if settings.collection not in existing:
        client.create_collection(
            collection_name=settings.collection,
            # every chunk gets two vectors: "dense" for meaning, "bm25" for keywords
            vectors_config={
                "dense": VectorParams(size=settings.embed_dim, distance=Distance.COSINE)
            },
            # IDF makes rare words count for more than common ones
            sparse_vectors_config={"bm25": SparseVectorParams(modifier=Modifier.IDF)},
        )

    # Every query filters on these fields. Qdrant Cloud refuses to filter on a field
    # without an index, and an index also makes the filter faster. Safe to repeat.
    for field in ("user_id", "doc_id", "file_hash"):
        client.create_payload_index(
            collection_name=settings.collection,
            field_name=field,
            field_schema=PayloadSchemaType.KEYWORD,
        )


def _where(user_id: str, **extra: str) -> Filter:
    """Filter to one user's chunks. Extra key=value pairs narrow it further.

    user_id is required, so no query can forget it.
    """
    wanted = {"user_id": user_id, **extra}
    return Filter(
        must=[FieldCondition(key=k, match=MatchValue(value=v)) for k, v in wanted.items()]
    )


def find_by_hash(user_id: str, file_hash: str) -> dict | None:
    """Return this user's stored copy of this exact file, or None if it's new."""
    # one matching chunk is enough to know the file is already there
    points, _ = client.scroll(
        collection_name=settings.collection,
        scroll_filter=_where(user_id, file_hash=file_hash),
        limit=1,
        with_payload=True,
        with_vectors=False,
    )
    return points[0].payload if points else None


def add_chunks(
    user_id: str,
    doc_id: str,
    filename: str,
    file_hash: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
    keywords: list[SparseVector],
) -> None:
    points = [
        PointStruct(
            id=str(uuid.uuid4()),
            vector={"dense": vec, "bm25": sparse},
            payload={
                "user_id": user_id,
                "doc_id": doc_id,
                "filename": filename,
                "file_hash": file_hash,
                "location": ch.location,
                "text": ch.text,
                "parent_id": f"{doc_id}:{ch.parent_number}",
                "parent_text": ch.parent_text,
                "parent_pages": ch.parent_pages,
            },
        )
        for ch, vec, sparse in zip(chunks, vectors, keywords)
    ]
    client.upsert(collection_name=settings.collection, points=points)


def list_documents(user_id: str) -> list[dict]:
    """One entry per file this user uploaded, with its chunk count."""
    documents = {}
    offset = None
    while True:
        # Qdrant returns chunks in pages, so keep going until there is no next page
        points, offset = client.scroll(
            collection_name=settings.collection,
            scroll_filter=_where(user_id),
            limit=256,
            offset=offset,
            with_payload=["doc_id", "filename"],
            with_vectors=False,
        )
        for point in points:
            doc_id = point.payload["doc_id"]
            doc = documents.setdefault(doc_id, {**point.payload, "chunks": 0})
            doc["chunks"] += 1
        if offset is None:
            return list(documents.values())


def delete_document(user_id: str, doc_id: str) -> int:
    """Remove every chunk of one of this user's documents. Returns how many were removed."""
    # the filter holds the user id, so a user can only ever delete their own files
    only_this = _where(user_id, doc_id=doc_id)
    removed = client.count(
        collection_name=settings.collection, count_filter=only_this, exact=True
    ).count
    if removed:
        client.delete(
            collection_name=settings.collection,
            points_selector=FilterSelector(filter=only_this),
            wait=True,  # don't answer until the chunks are really gone
        )
    return removed


def search(
    user_id: str,
    dense: list[float],
    sparse: SparseVector,
    limit: int,
    doc_id: str | None = None,
    mode: str = "hybrid",
) -> list[dict]:
    extra = {"doc_id": doc_id} if doc_id else {}
    only_mine = _where(user_id, **extra)
    # Qdrant can return chunks that share no word with the question (score 0), so drop them
    keyword_match = 0.001

    if mode == "hybrid":
        # run both searches, then merge them with Reciprocal Rank Fusion (RRF):
        # a chunk scores higher the nearer it is to the top of each list.
        # Each search needs the filter, otherwise it would look at everyone's chunks.
        request = {
            "prefetch": [
                Prefetch(query=dense, using="dense", filter=only_mine, limit=settings.candidates),
                Prefetch(
                    query=sparse,
                    using="bm25",
                    filter=only_mine,
                    limit=settings.candidates,
                    score_threshold=keyword_match,
                ),
            ],
            "query": FusionQuery(fusion=Fusion.RRF),
        }
    elif mode == "vector":
        request = {"query": dense, "using": "dense"}
    else:
        request = {"query": sparse, "using": "bm25", "score_threshold": keyword_match}

    result = client.query_points(
        collection_name=settings.collection,
        query_filter=only_mine,
        limit=limit,
        with_payload=True,
        **request,
    )
    return [{**p.payload, "score": p.score} for p in result.points]
