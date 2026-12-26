"""İş parçacığı güvenli uygulama kapsamlı SSE canlı yayın yöneticisi."""

import asyncio
import threading
from contextlib import suppress
from typing import Any

from backend.database import utc_now_iso

SubscriberEntry = tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any] | None]]


class EventBroadcaster:
    """Senkron rotalar ve asenkron görevlerden güvenli SSE olay dağıtımı yapar."""

    def __init__(self, max_queue_size: int = 100) -> None:
        self._max_queue_size = max_queue_size
        self._lock = threading.Lock()
        self._subscribers: set[SubscriberEntry] = set()

    @staticmethod
    def _enqueue_nonblocking(
        queue: asyncio.Queue[dict[str, Any] | None],
        item: dict[str, Any] | None,
    ) -> None:
        # [IS-MANTIGI] Yavaş istemci diğerlerini kilitlemesin diye en eski olay atılır
        if queue.full():
            with suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        with suppress(asyncio.QueueFull):
            queue.put_nowait(item)

    def subscribe(self) -> SubscriberEntry:
        """Aktif olay döngüsü için yeni abone kuyruğu kaydeder."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=self._max_queue_size)
        entry: SubscriberEntry = (loop, queue)
        with self._lock:
            self._subscribers.add(entry)
        return entry

    def unsubscribe(self, entry: SubscriberEntry) -> None:
        """Ayrılan SSE istemcisini abone listesinden çıkarır."""
        with self._lock:
            self._subscribers.discard(entry)

    def publish(self, event_type: str, data: dict[str, Any] | None = None) -> int:
        """Olayı tüm aktif abonelere iş parçacığı güvenli biçimde iletir."""
        # [IS-MANTIGI] Olay yükü zaman damgasıyla hazırlanır ve abonelere dağıtılır
        payload: dict[str, Any] = {
            "type": event_type,
            "timestamp": utc_now_iso(),
            **(data or {}),
        }
        with self._lock:
            subscribers = list(self._subscribers)

        delivered = 0
        for loop, queue in subscribers:
            if loop.is_closed():
                continue
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(self._enqueue_nonblocking, queue, payload)
                delivered += 1
        return delivered

    def close_all(self) -> None:
        """Sunucu kapanışında tüm açık SSE akışlarını sonlandırma işaretiyle kapatır."""
        # [IS-MANTIGI] Kapanışta None işareti yollanarak bekleyen akışlar hemen çıkar
        with self._lock:
            subscribers = list(self._subscribers)
            self._subscribers.clear()

        for loop, queue in subscribers:
            if loop.is_closed():
                continue
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(self._enqueue_nonblocking, queue, None)
