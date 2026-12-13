from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import settings
from app.graph.builder import CompiledGraph, build_graph

if TYPE_CHECKING:
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer


def _build_serde() -> JsonPlusSerializer | None:
    """Build the checkpoint serializer, registering pydantic state types.

    Without this, LangGraph warns (and future versions will refuse) when
    checkpointing pydantic models such as ToolCallRecord.
    """
    try:
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

        return JsonPlusSerializer(allowed_msgpack_modules=[("app.models.state", "ToolCallRecord")])
    except Exception:
        return None


_graph: CompiledGraph | None = None
_pool: AsyncConnectionPool | None = None
_init_lock = asyncio.Lock()


async def init_graph() -> CompiledGraph:
    global _pool, _graph
    async with _init_lock:
        if _graph is not None:
            return _graph
        pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
            conninfo=settings.database_url.replace("+asyncpg", ""),
            min_size=2,
            max_size=10,
            # Checkpoint migrations create indexes concurrently and require autocommit.
            kwargs={"autocommit": True, "row_factory": dict_row},
            open=False,
            timeout=30,
        )
        await pool.open()
        serde = _build_serde()
        # ``AsyncPostgresSaver`` accepts the pool as the positional ``conn``
        # argument (it is not a ``pool`` keyword).
        checkpointer = AsyncPostgresSaver(pool, serde=serde)  # type: ignore[arg-type]
        try:
            await checkpointer.setup()
            _graph = build_graph(checkpointer=checkpointer)
        except BaseException:
            await pool.close()
            raise
        _pool = pool
        return _graph


async def get_graph() -> AsyncGenerator[CompiledGraph, None]:
    yield await init_graph()


async def shutdown_graph() -> None:
    global _pool, _graph
    if _pool is not None:
        with suppress(Exception):
            await _pool.close()
        _pool = None
    _graph = None
