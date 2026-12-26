"""Ödeme simülasyonu, bilet listeleme, SVG QR indirme ve bilet iptal rotaları."""

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status

from backend.schemas import CheckoutRequest, CheckoutResponse, TicketResponse
from backend.services.checkout import (
    CheckoutConflictError,
    CheckoutNotFoundError,
    cancel_ticket,
    execute_checkout,
    get_ticket_qr_svg,
    list_tickets,
)

router = APIRouter(prefix="/api", tags=["checkout"])

SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@router.post("/checkout", response_model=CheckoutResponse, status_code=status.HTTP_201_CREATED)
def checkout_order(
    payload: CheckoutRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> CheckoutResponse:
    """Idempotency-Key ile korumalı dört senaryolu ödeme işlemini yürütür."""
    # [ROTA] Zorunlu Idempotency-Key doğrulanır ve ödeme senaryosu işletilir
    if idempotency_key is None or not idempotency_key.strip():
        raise HTTPException(
            status_code=422,
            detail="Idempotency-Key başlığı boş bırakılamaz.",
        )

    db_path: Path = request.app.state.db_path
    try:
        http_status, body, is_replay = execute_checkout(
            db_path=db_path,
            idempotency_key=idempotency_key.strip(),
            event_id=payload.event_id,
            lock_token=payload.lock_token,
            buyer_name=payload.buyer_name,
            buyer_email=payload.buyer_email,
            scenario=payload.scenario,
        )
    except CheckoutNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.detail) from exc
    except CheckoutConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.detail) from exc

    if not is_replay:
        sse_hub = request.app.state.sse_hub
        if body["status"] == "PAID":
            sse_hub.publish(
                "seats_updated",
                {
                    "event_id": body["event_id"],
                    "action": "sold",
                    "seat_codes": body["seat_codes"],
                },
            )
            sse_hub.publish(
                "tickets_updated",
                {
                    "event_id": body["event_id"],
                    "action": "created",
                    "ticket_codes": [str(t["ticket_code"]) for t in body["tickets"]],
                },
            )
        else:
            sse_hub.publish(
                "seats_updated",
                {
                    "event_id": body["event_id"],
                    "action": "released",
                    "seat_codes": body["released_seat_codes"],
                },
            )

    response.status_code = http_status
    return CheckoutResponse(**body)


@router.get("/tickets", response_model=list[TicketResponse])
def get_tickets(
    request: Request,
    event_id: int | None = Query(default=None, gt=0),
    ticket_status: Literal["VALID", "CHECKED_IN", "CANCELLED"] | None = Query(
        default=None,
        alias="status",
    ),
) -> list[TicketResponse]:
    """Oluşturulan biletleri isteğe bağlı etkinlik ve durum filtresiyle listeler."""
    # [ROTA] Biletler satır içi SVG QR kodlarıyla birlikte listelenir
    db_path: Path = request.app.state.db_path
    items = list_tickets(db_path=db_path, event_id=event_id, status_filter=ticket_status)
    return [TicketResponse(**item) for item in items]


@router.get("/tickets/{ticket_code}/qr.svg")
def download_ticket_qr_svg(ticket_code: str, request: Request) -> Response:
    """Belirtilen biletin indirilebilir SVG QR dosyasını döndürür."""
    # [ROTA] Güvenli dosya adıyla indirilebilir SVG QR yanıtı üretilir
    db_path: Path = request.app.state.db_path
    try:
        resolved_code, svg_content = get_ticket_qr_svg(db_path=db_path, ticket_code=ticket_code)
    except CheckoutNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.detail) from exc

    safe_filename = resolved_code if SAFE_FILENAME_RE.match(resolved_code) else "ticket-qr"
    return Response(
        content=svg_content,
        media_type="image/svg+xml",
        headers={"Content-Disposition": f'attachment; filename="{safe_filename}.svg"'},
    )


@router.post("/tickets/{ticket_code}/cancel", response_model=TicketResponse)
def cancel_ticket_route(ticket_code: str, request: Request) -> TicketResponse:
    """Geçerli bileti iptal edip koltuğu yeniden satışa açar."""
    # [ROTA] Bilet iptal edilir ve koltuk müsait duruma döner
    db_path: Path = request.app.state.db_path
    try:
        updated = cancel_ticket(db_path=db_path, ticket_code=ticket_code)
    except CheckoutNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.detail) from exc
    except CheckoutConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.detail) from exc

    sse_hub = request.app.state.sse_hub
    sse_hub.publish(
        "seats_updated",
        {
            "event_id": updated["event_id"],
            "action": "released",
            "seat_codes": [updated["seat_code"]],
        },
    )
    sse_hub.publish(
        "tickets_updated",
        {
            "event_id": updated["event_id"],
            "action": "cancelled",
            "ticket_code": updated["ticket_code"],
        },
    )
    return TicketResponse(**updated)
