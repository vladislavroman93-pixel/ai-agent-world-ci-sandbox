from collections import defaultdict
from uuid import UUID
from .schemas import MemoryRecord

class AgentMemory:
    """In-process prototype memory; replace with durable storage before deployment."""
    def __init__(self) -> None:
        self._items: dict[UUID, list[MemoryRecord]] = defaultdict(list)

    def add(self, item: MemoryRecord) -> MemoryRecord:
        self._items[item.agent_id].append(item)
        return item

    def list(self, agent_id: UUID, limit: int = 50) -> list[MemoryRecord]:
        return self._items[agent_id][-limit:]

    def delete(self, agent_id: UUID, memory_id: UUID) -> bool:
        items = self._items.get(agent_id, [])
        for index, item in enumerate(items):
            if item.id == memory_id:
                del items[index]
                return True
        return False

    def clear(self) -> None:
        self._items.clear()
