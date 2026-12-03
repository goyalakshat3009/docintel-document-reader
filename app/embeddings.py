from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client.models import SparseVector

from .config import settings

# loaded once; the first run downloads the model (~130MB)
_model = TextEmbedding(model_name=settings.embed_model)
_bm25 = SparseTextEmbedding(model_name=settings.bm25_model)


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _model.embed(texts)]


def embed_query(query: str) -> list[float]:
    # bge models work better with this prefix on the *query* side only
    prefix = "Represent this sentence for searching relevant passages: "
    return embed_texts([prefix + query])[0]


def _to_sparse(embedding) -> SparseVector:
    # a sparse vector only stores the words that occur: (word id, weight) pairs
    return SparseVector(indices=embedding.indices.tolist(), values=embedding.values.tolist())


def bm25_texts(texts: list[str]) -> list[SparseVector]:
    return [_to_sparse(e) for e in _bm25.embed(texts)]


def bm25_query(query: str) -> SparseVector:
    # queries are weighted differently from documents, hence query_embed
    return _to_sparse(next(iter(_bm25.query_embed(query))))