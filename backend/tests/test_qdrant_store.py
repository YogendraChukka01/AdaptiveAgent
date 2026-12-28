from pathlib import Path

import pytest

from app.services.retrieval.vector_store.base import VectorStoreConfig
from app.services.retrieval.vector_store.qdrant_store import QdrantVectorStore, close_qdrant_clients


@pytest.fixture
def store(tmp_path: Path):
    vector_store = QdrantVectorStore(
        VectorStoreConfig(qdrant_path=str(tmp_path / "vectors"), collection_name="documents")
    )
    yield vector_store
    close_qdrant_clients()


def test_empty_store(store: QdrantVectorStore) -> None:
    assert store.count() == 0
    assert store.query_similar([1.0, 0.0])["documents"] == [[]]


def test_ingestion_retrieval_and_metadata_filter(store: QdrantVectorStore) -> None:
    store.add_documents(
        ["file-one-chunk0", "file-two-chunk0"],
        [[1.0, 0.0], [0.0, 1.0]],
        ["first", "second"],
        [{"source": "one"}, {"source": "two"}],
    )
    result = store.query_similar([1.0, 0.0], n_results=2)
    assert result["documents"][0][0] == "first"
    assert result["distances"][0][0] == pytest.approx(0.0)
    assert store.query_similar([1.0, 0.0], where={"source": "two"})["documents"] == [["second"]]
    assert store.count() == 2
    store.delete(["file-one-chunk0"])
    assert store.count() == 1


def test_persistence_and_thread_isolation(store: QdrantVectorStore) -> None:
    store.add_documents(
        ["thread-a", "thread-b"],
        [[1.0, 0.0], [1.0, 0.0]],
        ["private a", "private b"],
        [{"thread_id": "a"}, {"thread_id": "b"}],
    )
    close_qdrant_clients()
    reopened = QdrantVectorStore(store.config)
    assert reopened.count() == 2
    assert reopened.query_similar([1.0, 0.0], where={"thread_id": "a"})["documents"] == [
        ["private a"]
    ]
    reopened.delete_where({"thread_id": "a"})
    assert reopened.query_similar([1.0, 0.0])["documents"] == [["private b"]]
    with pytest.raises(ValueError):
        reopened.delete_where({})


def test_invalid_input_rejected(store: QdrantVectorStore) -> None:
    with pytest.raises(ValueError):
        store.add_documents(["id"], [[1.0]], [])
    with pytest.raises(ValueError):
        store.add_documents(["a", "b"], [[1.0], [1.0, 2.0]], ["a", "b"])


def test_get_or_create_collection_requires_dimension(store: QdrantVectorStore) -> None:
    with pytest.raises(ValueError, match="vector_size is required"):
        store.get_or_create_collection()

    collection = store.get_or_create_collection(vector_size=2)
    assert collection.config.params.vectors.size == 2
    assert store.count() == 0


def test_get_or_create_collection_rejects_invalid_dimension(store: QdrantVectorStore) -> None:
    for vector_size in (0, -1, True, 2.5, "2"):
        with pytest.raises(ValueError, match="vector_size must be a positive integer"):
            store.get_or_create_collection(vector_size=vector_size)  # type: ignore[arg-type]


def test_list_ids_is_scoped_to_metadata(store: QdrantVectorStore) -> None:
    store.add_documents(
        ["thread-a-one", "thread-a-two", "thread-b-one"],
        [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]],
        ["a1", "a2", "b1"],
        [{"thread_id": "a"}, {"thread_id": "a"}, {"thread_id": "b"}],
    )
    assert set(store.list_ids({"thread_id": "a"})) == {"thread-a-one", "thread-a-two"}
    assert set(store.list_ids({"thread_id": "b"})) == {"thread-b-one"}
    with pytest.raises(ValueError, match="unfiltered"):
        store.list_ids({})
