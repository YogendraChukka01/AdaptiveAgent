from __future__ import annotations

from threading import RLock
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import QdrantClient, models

from app.services.retrieval.vector_store.base import BaseVectorStore

_LOCK = RLock()
_CLIENTS: dict[tuple[str, str, bool], QdrantClient] = {}


def close_qdrant_clients() -> None:
    with _LOCK:
        for client in _CLIENTS.values():
            client.close()
        _CLIENTS.clear()


class QdrantVectorStore(BaseVectorStore):
    """Persistent local Qdrant by default; optional remote Qdrant."""

    def _get_client(self) -> QdrantClient:
        key = (self.config.qdrant_url, self.config.qdrant_path, self.config.qdrant_grpc)
        with _LOCK:
            if key not in _CLIENTS:
                if self.config.qdrant_url:
                    client = QdrantClient(
                        url=self.config.qdrant_url, prefer_grpc=self.config.qdrant_grpc
                    )
                else:
                    client = QdrantClient(
                        path=self.config.qdrant_path, force_disable_check_same_thread=True
                    )
                _CLIENTS[key] = client
            return _CLIENTS[key]

    def _point_id(self, doc_id: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"{self.config.collection_name}:{doc_id}"))

    def _filter(self, where: dict[str, Any] | None) -> models.Filter | None:
        if not where:
            return None
        conditions: list[models.Condition] = []
        for key, value in where.items():
            if not isinstance(value, (str, int, bool)):
                raise ValueError(
                    "Only scalar string, integer and boolean metadata filters supported"
                )
            conditions.append(
                models.FieldCondition(key=f"metadata.{key}", match=models.MatchValue(value=value))
            )
        return models.Filter(must=conditions)

    def add_documents(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        if len(ids) != len(embeddings) or len(ids) != len(documents):
            raise ValueError("Document IDs, embeddings and texts must have equal lengths")
        if metadatas is not None and len(metadatas) != len(ids):
            raise ValueError("Metadata length must match IDs")
        if not ids:
            return
        size = len(embeddings[0])
        if not size or any(len(vector) != size for vector in embeddings):
            raise ValueError("Embeddings must have one nonzero dimension")
        with _LOCK:
            client = self._get_client()
            name = self.config.collection_name
            if not client.collection_exists(name):
                client.create_collection(
                    collection_name=name,
                    vectors_config=models.VectorParams(size=size, distance=models.Distance.COSINE),
                )
            client.upsert(
                collection_name=name,
                points=[
                    models.PointStruct(
                        id=self._point_id(doc_id),
                        vector=vector,
                        payload={
                            "document_id": doc_id,
                            "page_content": document,
                            "metadata": metadatas[i] if metadatas is not None else {},
                        },
                    )
                    for i, (doc_id, vector, document) in enumerate(
                        zip(ids, embeddings, documents, strict=True)
                    )
                ],
                wait=True,
            )

    def query_similar(
        self,
        query_embedding: list[float],
        n_results: int = 20,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with _LOCK:
            client = self._get_client()
            name = self.config.collection_name
            if not client.collection_exists(name):
                return {"documents": [[]], "metadatas": [[]], "distances": [[]]}
            hits = client.query_points(
                collection_name=name,
                query=query_embedding,
                query_filter=self._filter(where),
                limit=n_results,
                with_payload=True,
            ).points
            payloads = [hit.payload or {} for hit in hits]
            return {
                "documents": [[p.get("page_content", "") for p in payloads]],
                "metadatas": [[p.get("metadata", {}) for p in payloads]],
                "distances": [[1.0 - float(hit.score) for hit in hits]],
            }

    def list_ids(self, where: dict[str, Any]) -> list[str]:
        """List document IDs matching metadata filters, paging through the full result set."""
        if not where:
            raise ValueError("Refusing unfiltered ID listing")
        query_filter = self._filter(where)
        assert query_filter is not None
        with _LOCK:
            client = self._get_client()
            name = self.config.collection_name
            if not client.collection_exists(name):
                return []
            ids: list[str] = []
            offset = None
            while True:
                points, offset = client.scroll(
                    collection_name=name,
                    scroll_filter=query_filter,
                    limit=256,
                    offset=offset,
                    with_payload=["document_id"],
                    with_vectors=False,
                )
                ids.extend(
                    str(point.payload["document_id"])
                    for point in points
                    if point.payload and point.payload.get("document_id") is not None
                )
                if offset is None:
                    return ids

    def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        with _LOCK:
            client = self._get_client()
            if client.collection_exists(self.config.collection_name):
                client.delete(
                    collection_name=self.config.collection_name,
                    points_selector=models.PointIdsList(points=[self._point_id(i) for i in ids]),
                    wait=True,
                )

    def delete_where(self, where: dict[str, Any]) -> None:
        if not where:
            raise ValueError("Refusing unfiltered deletion")
        query_filter = self._filter(where)
        assert query_filter is not None
        with _LOCK:
            client = self._get_client()
            if client.collection_exists(self.config.collection_name):
                client.delete(
                    collection_name=self.config.collection_name,
                    points_selector=models.FilterSelector(filter=query_filter),
                    wait=True,
                )

    def count(self) -> int:
        with _LOCK:
            client = self._get_client()
            if not client.collection_exists(self.config.collection_name):
                return 0
            return client.count(self.config.collection_name, exact=True).count

    def get_or_create_collection(
        self, name: str | None = None, vector_size: int | None = None
    ) -> Any:
        """Return a collection, creating an empty one only with an explicit vector size.

        Qdrant requires vector dimensions at collection creation time. Refuse to
        guess dimensions when an empty collection is requested.
        """
        collection_name = name or self.config.collection_name
        with _LOCK:
            client = self._get_client()
            if client.collection_exists(collection_name):
                return client.get_collection(collection_name)
            if vector_size is None:
                raise ValueError("vector_size is required to create a new Qdrant collection")
            if (
                isinstance(vector_size, bool)
                or not isinstance(vector_size, int)
                or vector_size <= 0
            ):
                raise ValueError("vector_size must be a positive integer")
            client.create_collection(
                collection_name=collection_name,
                vectors_config=models.VectorParams(
                    size=vector_size, distance=models.Distance.COSINE
                ),
            )
            return client.get_collection(collection_name)
