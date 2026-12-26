"""Atomik çoklu koltuk kilitleme ve kilit çözme HTTP rotaları."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from backend.schemas import LockReleaseResponse, LockRequest, LockResponse, SeatResponse
from backend.services.locks import (
    LockNotFoundError,
    SeatConflictError,
    SeatLimitError,
    lock_seats,
    release_lock,
)

router = APIRouter(prefix="/api", tags=["locks"])


@router.post("/locks", response_model=LockResponse, status_code=status.HTTP_201_CREATED)
def create_lock(payload: LockRequest, request: Request) -> LockResponse | JSONResponse:
    """Seçilen 1 ile 4 arası koltuğu atomik olarak kilitler."""
    # [ROTA] Çoklu koltuk kilidi alınır, çakışmada 409 döner
    db_path: Path = request.app.state.db_path
    try:
        result = lock_seats(
            db_path=db_path,
            event_id=payload.event_id,
            seat_ids=payload.seat_ids,
            lock_token=payload.lock_token,
        )
    except LockNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.detail) from exc
    except SeatLimitError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.detail) from exc
    except SeatConflictError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": exc.detail,
                "conflicting_seat_codes": exc.conflicting_seat_codes,
            },
        )

    request.app.state.sse_hub.publish(
        "seats_updated",
        {
            "event_id": result["event_id"],
            "action": "locked",
            "seat_codes": [str(seat["seat_code"]) for seat in result["seats"]],
        },
    )
    return LockResponse(
        lock_token=result["lock_token"],
        event_id=result["event_id"],
        expires_at=result["expires_at"],
        ttl_seconds=result["ttl_seconds"],
        server_time=result["server_time"],
        seats=[SeatResponse(**seat) for seat in result["seats"]],
    )


@router.delete("/locks/{lock_token}", response_model=LockReleaseResponse)
def delete_lock(
    lock_token: str,
    request: Request,
    seat_id: int | None = Query(default=None, gt=0),
) -> LockReleaseResponse:
    """Kilit anahtarına ait tek koltuğu veya tüm koltukları serbest bırakır."""
    # [ROTA] Kullanıcı isteğiyle koltuk kilidi çözülür
    db_path: Path = request.app.state.db_path
    result = release_lock(db_path=db_path, lock_token=lock_token, seat_id=seat_id)
    if result["released_count"] > 0:
        request.app.state.sse_hub.publish(
            "seats_updated",
            {
                "action": "released",
                "seat_codes": result["released_seat_codes"],
            },
        )
    return LockReleaseResponse(**result)
