from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.core.config import settings
from app.core.text import content_to_str
from app.services.llm import get_llm

logger = logging.getLogger(__name__)

_LLM_SEMAPHORE = asyncio.Semaphore(5)


class MemoryDistiller:
    """Background worker that periodically distills conversation threads into
    concise user-fact summaries stored in Qdrant for cross-session retrieval.

    Each fact is stored with the user/thread ID so that a future session can
    retrieve relevant context even when a different ``thread_id`` is used.
    """

    def __init__(self) -> None:
        self._task: asyncio.Task[Any] | None = None
        self._running = False

    def _get_store(self) -> Any:
        from app.services.retrieval.vector_store.factory import get_vector_store_config
        from app.services.retrieval.vector_store.qdrant_store import QdrantVectorStore

        config = get_vector_store_config().model_copy(
            update={"collection_name": "user_facts", "store_type": "qdrant"}
        )
        return QdrantVectorStore(config)

    async def start(self) -> None:
        """Start the background distillation loop."""
        if not settings.memory_distill_enabled:
            return
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info(
            "Memory distiller started (interval=%dm)",
            settings.memory_distill_interval_minutes,
        )

    async def _loop(self) -> None:
        interval = settings.memory_distill_interval_minutes * 60
        while self._running:
            await asyncio.sleep(interval)
            try:
                await self._distill()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Memory distillation error")

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _distill(self) -> None:
        """Extract facts from recent conversations and store them."""
        from app.services.memory.memory import memory_manager

        r = await memory_manager.get_redis()
        keys = []
        async for key in r.scan_iter(match="conversation:*", count=100):
            keys.append(key)
            if len(keys) >= 50:
                break
        if not keys:
            return

        total_facts = 0
        for key in keys:
            thread_id = key.split(":", 1)[1] if ":" in key else key
            entries = await r.lrange(key, -settings.memory_distill_max_messages, -1)
            if len(entries) < 4:
                continue

            messages = []
            for entry in entries:
                try:
                    obj = json.loads(entry)
                    role = obj.get("role", "user")
                    content = obj.get("content", "")
                    if content:
                        messages.append(f"{role}: {content}")
                except json.JSONDecodeError:
                    continue

            if not messages:
                continue

            facts = await self._extract_facts(messages)
            if facts:
                await self._store_facts(thread_id, facts)
                total_facts += len(facts)

        if total_facts:
            logger.info("Distilled %d facts from %d threads", total_facts, len(keys))

    async def _extract_facts(self, messages: list[str]) -> list[str]:
        """Use LLM to extract factual statements about the user."""
        async with _LLM_SEMAPHORE:
            try:
                from langchain_core.messages import HumanMessage

                def _call_llm() -> Any:
                    llm = get_llm(temperature=0.0, max_tokens=512)
                    conversation = "\n".join(messages[-20:])
                    prompt = (
                        "Extract key facts and durable preferences about this user "
                        "from the conversation. Return ONLY a JSON array of short "
                        "strings (one fact each). Include only facts that would be "
                        "useful in future conversations. Do not include transient "
                        "requests or opinions.\n\n"
                        f"Conversation:\n{conversation}\n\n"
                        'Return JSON array of fact strings, e.g. ["fact 1", "fact 2"]'
                    )
                    return llm.invoke([HumanMessage(content=prompt)])

                response = await asyncio.wait_for(asyncio.to_thread(_call_llm), timeout=120)
                content = content_to_str(response.content).strip()
                content = content.strip("`").strip()
                if content.startswith("json\n"):
                    content = content[5:]
                import re

                match = re.search(r"\[.*\]", content, re.DOTALL)
                if match:
                    parsed = json.loads(match.group())
                    return parsed if isinstance(parsed, list) else []
                parsed = json.loads(content)
                return parsed if isinstance(parsed, list) else []
            except Exception:
                logger.debug("Fact extraction failed")
                return []

    async def _store_facts(self, thread_id: str, facts: list[str]) -> None:
        """Replace a thread's facts without deleting the previous generation first."""
        if not facts:
            return
        from app.services.retrieval.embeddings.embedder import embed_texts

        now = datetime.now(UTC).isoformat()
        generation = uuid4().hex

        def _replace() -> None:
            embeddings = embed_texts(facts)
            store = self._get_store()
            old_ids = store.list_ids({"thread_id": thread_id})
            new_ids = [f"{thread_id}_fact_{generation}_{i}" for i in range(len(facts))]

            # Write the complete new generation first. If embedding or upsert fails,
            # the old generation remains untouched and retrievable.
            store.add_documents(
                ids=new_ids,
                embeddings=embeddings,
                documents=facts,
                metadatas=[
                    {
                        "thread_id": thread_id,
                        "generation": generation,
                        "extracted_at": now,
                        "source": "distillation",
                    }
                    for _ in facts
                ],
            )

            # Cleanup happens only after the new generation has been written.
            # A cleanup failure may leave duplicate generations, but never deletes
            # the only known-good generation.
            try:
                store.delete(old_ids)
            except Exception:
                logger.exception(
                    "New memory generation stored, but old generation cleanup failed "
                    "for thread %s",
                    thread_id,
                )

        await asyncio.to_thread(_replace)

    async def retrieve_facts(self, thread_id: str, query: str, k: int = 5) -> list[str]:
        """Retrieve facts scoped to the current thread; never expose another thread."""
        from app.services.retrieval.embeddings.embedder import embed_query

        def _query() -> list[str]:
            results = self._get_store().query_similar(
                embed_query(query), n_results=k, where={"thread_id": thread_id}
            )
            docs = results.get("documents", [[]])
            return list(docs[0]) if docs else []

        try:
            return await asyncio.to_thread(_query)
        except Exception:
            logger.debug("Fact retrieval failed", exc_info=True)
            return []


memory_distiller = MemoryDistiller()
