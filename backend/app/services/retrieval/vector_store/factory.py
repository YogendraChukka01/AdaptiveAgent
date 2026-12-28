from __future__ import annotations

from functools import lru_cache

from app.services.retrieval.vector_store.base import BaseVectorStore, VectorStoreConfig


@lru_cache(maxsize=1)
def get_vector_store_config() -> VectorStoreConfig:
    from app.core.config import settings

    return VectorStoreConfig(
        store_type=settings.vector_store_type,
        collection_name=settings.vector_store_collection,
        chroma_persist_directory=settings.chroma_persist_directory,
        pg_connection_string=settings.pgvector_connection_string,
        qdrant_url=settings.qdrant_url,
        qdrant_path=settings.qdrant_path,
        qdrant_grpc=settings.qdrant_grpc,
        pinecone_api_key=settings.pinecone_api_key,
        pinecone_index_name=settings.pinecone_index_name,
    )


def get_vector_store() -> BaseVectorStore:
    config = get_vector_store_config()
    store_type = config.store_type.lower()
    if store_type == "qdrant":
        from app.services.retrieval.vector_store.qdrant_store import QdrantVectorStore

        return QdrantVectorStore(config)
    if store_type == "pgvector":
        from app.services.retrieval.vector_store.pgvector_store import PGVectorStore

        return PGVectorStore(config)
    if store_type == "pinecone":
        from app.services.retrieval.vector_store.pinecone_store import PineconeVectorStore

        return PineconeVectorStore(config)
    raise ValueError(
        f"Unsupported vector store {store_type!r}. Chroma is disabled for security; "
        "use qdrant and re-ingest backed-up documents."
    )
