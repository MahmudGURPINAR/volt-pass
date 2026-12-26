"""Canlı güncellemeler için SSE (Server-Sent Events) yayın rotası."""

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from backend.services.sse import EventBroadcaster

router = APIRouter(prefix="/api", tags=["stream"])

DEFAULT_KEEPALIVE_SECONDS = 15.0


@router.get("/stream")
async def stream_events(request: Request) -> StreamingResponse:
    """Açık istemcilere anlık koltuk, bilet, kapı ve ayar olaylarını aktarır."""
    # [ROTA] SSE bağlantısı açılır, kapanışta abone kaydı güvenle silinir
    sse_hub: EventBroadcaster = request.app.state.sse_hub
    keepalive_seconds = float(
        getattr(request.app.state, "sse_keepalive_seconds", DEFAULT_KEEPALIVE_SECONDS)
    )

    async def event_generator() -> AsyncIterator[str]:
        subscription = sse_hub.subscribe()
        _, queue = subscription
        try:
            yield 'event: connected\ndata: {"status":"connected"}\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue

                if message is None:
                    break

                event_type = str(message.get("type", "message"))
                serialized = json.dumps(message, ensure_ascii=False)
                yield f"event: {event_type}\ndata: {serialized}\n\n"
        except asyncio.CancelledError:
            return
        finally:
            sse_hub.unsubscribe(subscription)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
