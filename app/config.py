from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    groq_api_key: str
    groq_model: str = "openai/gpt-oss-120b"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None  # only needed for Qdrant Cloud
    collection: str = "documents_parents"  # new name: the stored layout changed

    # Groq has no embeddings endpoint, so we embed locally (small + fast on CPU)
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_dim: int = 384

    # parent-child chunking (sizes are in characters)
    child_size: int = 400      # small pieces: these are searched
    chunk_overlap: int = 60
    parent_size: int = 1200    # larger blocks: these are given to the model
    top_k: int = 5

    # keyword search (BM25) runs next to vector search
    bm25_model: str = "Qdrant/bm25"
    search_mode: Literal["hybrid", "vector", "bm25"] = "hybrid"
    candidates: int = 20  # how many results each search hands to the merge step

    # a reranker re-reads the best candidates and puts them in a better order
    reranker: Literal["none", "cross-encoder", "groq"] = "none"
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"  # small, runs on CPU
    rerank_candidates: int = 20  # how many chunks the reranker gets to choose from

    # let Groq turn the question into a clearer search query before searching
    query_rewriting: bool = False

    # Redis remembers answers, so a repeated question skips search and Groq
    cache_enabled: bool = True
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 3600

    # signs the login tokens; no default on purpose, so it must be set in .env
    jwt_secret: str = Field(min_length=32)
    token_minutes: int = 60
    users_db: str = "users.db"

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
