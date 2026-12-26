import sys
from types import SimpleNamespace

import pytest

from app.services.memory.memory_worker import MemoryDistiller


class FakeStore:
    def __init__(self, fail_upsert: bool = False) -> None:
        self.fail_upsert = fail_upsert
        self.deleted: list[str] = []
        self.added: list[str] = []
        self.events: list[str] = []

    def list_ids(self, where: dict[str, str]) -> list[str]:
        assert where == {"thread_id": "thread-1"}
        return ["old-fact-0", "old-fact-1"]

    def add_documents(self, ids, embeddings, documents, metadatas) -> None:
        self.events.append("add")
        if self.fail_upsert:
            raise RuntimeError("simulated Qdrant upsert failure")
        self.added.extend(ids)

    def delete(self, ids: list[str]) -> None:
        self.events.append("delete")
        self.deleted.extend(ids)


@pytest.mark.asyncio
async def test_failed_new_generation_keeps_old_facts(monkeypatch) -> None:
    store = FakeStore(fail_upsert=True)
    distiller = MemoryDistiller()
    monkeypatch.setattr(distiller, "_get_store", lambda: store)
    monkeypatch.setitem(
        sys.modules,
        "app.services.retrieval.embeddings.embedder",
        SimpleNamespace(embed_texts=lambda facts: [[0.1, 0.2] for _ in facts]),
    )

    with pytest.raises(RuntimeError, match="simulated Qdrant upsert failure"):
        await distiller._store_facts("thread-1", ["new fact"])

    assert store.events == ["add"]
    assert store.deleted == []


@pytest.mark.asyncio
async def test_old_facts_are_deleted_only_after_new_generation_is_written(monkeypatch) -> None:
    store = FakeStore()
    distiller = MemoryDistiller()
    monkeypatch.setattr(distiller, "_get_store", lambda: store)
    monkeypatch.setitem(
        sys.modules,
        "app.services.retrieval.embeddings.embedder",
        SimpleNamespace(embed_texts=lambda facts: [[0.1, 0.2] for _ in facts]),
    )

    await distiller._store_facts("thread-1", ["new fact"])

    assert store.events == ["add", "delete"]
    assert len(store.added) == 1
    assert store.added[0].startswith("thread-1_fact_")
    assert store.deleted == ["old-fact-0", "old-fact-1"]
