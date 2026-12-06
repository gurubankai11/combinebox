import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from app.api.ws import ws_manager
from app.db.database import get_db, utc_now_iso


@dataclass
class ActiveExecution:
    task_id: str
    abort_event: asyncio.Event = field(default_factory=asyncio.Event)
    tasks: set[asyncio.Task[object]] = field(default_factory=set)
    killed: bool = False


class ExecutionRegistry:
    """
    Tracks all in-flight agent executions and powers both per-task cancellation
    and the immediate Global Kill Switch (Refinement #7).
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._active: dict[str, ActiveExecution] = {}

    async def register_task(self, task_id: str) -> ActiveExecution:
        async with self._lock:
            entry = ActiveExecution(task_id=task_id)
            self._active[task_id] = entry
            return entry

    async def attach_asyncio_task(self, task_id: str, handle: asyncio.Task[object]) -> None:
        async with self._lock:
            if task_id in self._active:
                self._active[task_id].tasks.add(handle)

    async def unregister_task(self, task_id: str) -> None:
        async with self._lock:
            self._active.pop(task_id, None)

    def active_count(self) -> int:
        return len(self._active)

    def active_task_ids(self) -> list[str]:
        return list(self._active.keys())

    async def cancel_task(self, task_id: str, reason: str = "cancelled", db_path: Path | None = None) -> bool:
        async with self._lock:
            entry = self._active.get(task_id)
            if not entry:
                return False
            entry.abort_event.set()
            handles = list(entry.tasks)

        for h in handles:
            if not h.done():
                h.cancel()

        conn = await get_db(db_path)
        try:
            await conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (reason, utc_now_iso(), task_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        await ws_manager.broadcast(
            "task_cancelled",
            {"task_id": task_id, "status": reason},
        )
        return True

    async def trigger_global_kill_switch(self, db_path: Path | None = None) -> dict[str, object]:
        async with self._lock:
            entries = list(self._active.values())
            self._active.clear()

        killed_ids: list[str] = []
        for entry in entries:
            killed_ids.append(entry.task_id)
            entry.killed = True
            entry.abort_event.set()
            for h in entry.tasks:
                if not h.done():
                    h.cancel()

        conn = await get_db(db_path)
        try:
            now = utc_now_iso()
            await conn.execute(
                "UPDATE tasks SET status = 'killed', updated_at = ? WHERE status IN ('running', 'pending')",
                (now,),
            )
            await conn.commit()
        finally:
            await conn.close()

        payload = {
            "killed_task_ids": killed_ids,
            "killed_count": len(killed_ids),
            "timestamp": utc_now_iso(),
        }
        await ws_manager.broadcast("kill_switch_activated", payload)
        return payload


execution_registry = ExecutionRegistry()
