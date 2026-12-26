"""Kapı QR doğrulama, denetim günlüğü, durum geçişleri ve operasyon metrik rotaları."""

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Query, Request

from backend.schemas import (
    GateAuditLogResponse,
    GateVerifyRequest,
    GateVerifyResponse,
    OperationsMetricsResponse,
    StateTransitionResponse,
)
from backend.services.gate import (
    get_operations_metrics,
    list_gate_logs,
    list_state_transitions,
    verify_gate_qr,
)
from backend.services.locks import cleanup_expired_locks

router = APIRouter(prefix="/api", tags=["gate"])


@router.post("/gate/verify", response_model=GateVerifyResponse)
def verify_gate_route(payload: GateVerifyRequest, request: Request) -> GateVerifyResponse:
    """Kapıda okutulan QR kodunu dört senaryoya göre atomik doğrular."""
    # [ROTA] Kapı doğrulaması yürütülür ve canlı SSE olayı yayınlanır
    db_path: Path = request.app.state.db_path
    outcome = verify_gate_qr(db_path=db_path, qr_payload=payload.qr_payload)

    sse_hub = request.app.state.sse_hub
    sse_hub.publish(
        "gate_scanned",
        {
            "result": outcome["result"],
            "ticket_code": outcome["ticket_code"],
            "event_id": outcome["event_id"],
            "seat_code": outcome["seat_code"],
        },
    )
    if outcome["result"] == "VALID":
        sse_hub.publish(
            "tickets_updated",
            {
                "event_id": outcome["event_id"],
                "action": "checked_in",
                "ticket_code": outcome["ticket_code"],
            },
        )
    return GateVerifyResponse(**outcome)


@router.get("/gate/logs", response_model=list[GateAuditLogResponse])
def get_gate_logs(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    event_id: int | None = Query(default=None, gt=0),
    result: Literal["VALID", "ALREADY_USED", "INVALID_SIGNATURE", "CANCELLED"] | None = Query(
        default=None,
    ),
) -> list[GateAuditLogResponse]:
    """Kapı denetim kayıtlarını en yeniden eskiye listeler."""
    # [ROTA] Filtrelenebilir kapı denetim günlüğü okunur
    db_path: Path = request.app.state.db_path
    rows = list_gate_logs(db_path=db_path, limit=limit, event_id=event_id, result=result)
    return [GateAuditLogResponse(**row) for row in rows]


@router.get("/operations/metrics", response_model=OperationsMetricsResponse)
def get_metrics_route(
    request: Request,
    event_id: int | None = Query(default=None, gt=0),
) -> OperationsMetricsResponse:
    """Canlı doluluk, gelir, kapı girişi ve etkinlik kırılım metriklerini döndürür."""
    # [ROTA] Süresi dolan kilitler temizlenir ve canlı operasyon metrikleri döner
    db_path: Path = request.app.state.db_path
    expired_count = cleanup_expired_locks(db_path)
    if expired_count > 0:
        request.app.state.sse_hub.publish(
            "seats_updated",
            {"action": "expired", "expired_count": expired_count},
        )
    metrics = get_operations_metrics(db_path=db_path, event_id=event_id)
    return OperationsMetricsResponse(**metrics)


@router.get("/operations/transitions", response_model=list[StateTransitionResponse])
def get_transitions_route(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    event_id: int | None = Query(default=None, gt=0),
) -> list[StateTransitionResponse]:
    """Koltuk ve bilet yaşam döngüsü durum geçişlerini listeler."""
    # [ROTA] Canlı durum geçiş günlüğü en yeniden eskiye döner
    db_path: Path = request.app.state.db_path
    rows = list_state_transitions(db_path=db_path, limit=limit, event_id=event_id)
    return [StateTransitionResponse(**row) for row in rows]
