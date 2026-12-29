"""İdempotent ödeme, HMAC-SHA256 SVG QR, bilet listesi ve iptal/iade testleri."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.services.checkout as checkout_service
from backend.database import format_utc_iso, read_connection, utc_now, write_transaction
from backend.services.qr import verify_qr_payload

TICKET_CODE_RE = re.compile(r"^QR-\d{4,6}-TR$")


def _lock_sample_seats(
    client: TestClient,
    event_index: int = 0,
    count: int = 3,
    offset: int = 0,
) -> tuple[int, list[dict], str]:
    events = client.get("/api/events").json()
    event_id = int(events[event_index]["id"])
    detail = client.get(f"/api/events/{event_id}").json()
    chosen = detail["seats"][offset : offset + count]
    lock_resp = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat["id"] for seat in chosen]},
    )
    assert lock_resp.status_code == 201
    return event_id, chosen, str(lock_resp.json()["lock_token"])


def test_multi_seat_success_checkout_qr_and_revenue(client: TestClient, db_path: Path) -> None:
    """Üç koltuklu başarılı ödeme 201 dönmeli, imzalı SVG QR biletler üretip geliri artırmalıdır."""
    event_id, chosen, lock_token = _lock_sample_seats(client, event_index=0, count=3)
    expected_total = sum(int(seat["price"]) for seat in chosen)

    resp = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-success-001"},
        json={
            "event_id": event_id,
            "lock_token": lock_token,
            "buyer_name": "Deniz Kaya",
            "buyer_email": "deniz@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "PAID"
    assert body["scenario"] == "SUCCESS"
    assert body["total_amount"] == expected_total
    assert body["released_seat_codes"] == []
    assert len(body["tickets"]) == 3

    codes = {ticket["ticket_code"] for ticket in body["tickets"]}
    assert len(codes) == 3
    for ticket in body["tickets"]:
        assert TICKET_CODE_RE.match(ticket["ticket_code"])
        assert ticket["status"] == "VALID"
        assert "<svg" in ticket["qr_svg"]
        assert ticket["qr_svg_url"] == f"/api/tickets/{ticket['ticket_code']}/qr.svg"

        parsed = verify_qr_payload(ticket["qr_payload"])
        assert parsed is not None
        assert parsed.ticket_code == ticket["ticket_code"]
        assert parsed.event_id == event_id
        assert parsed.seat_code == ticket["seat_code"]

    refreshed = client.get(f"/api/events/{event_id}").json()
    assert refreshed["sold_seats"] == 3
    assert refreshed["locked_seats"] == 0
    assert refreshed["available_seats"] == 67
    assert refreshed["revenue_tl"] == expected_total

    with read_connection(db_path) as conn:
        sold_transitions = conn.execute(
            """
            SELECT from_state, to_state, actor, ticket_code
            FROM state_transitions
            WHERE to_state = 'SOLD'
            """
        ).fetchall()
    assert len(sold_transitions) == 3
    assert all(
        row["from_state"] == "LOCKED"
        and row["actor"] == "PAYMENT"
        and row["ticket_code"] in codes
        for row in sold_transitions
    )


def test_tampered_qr_payload_fails_verification(client: TestClient) -> None:
    """QR metnindeki herhangi bir karakter değişimi HMAC doğrulamasından geçmemelidir."""
    event_id, _, lock_token = _lock_sample_seats(client, count=1)
    resp = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-tamper-001"},
        json={
            "event_id": event_id,
            "lock_token": lock_token,
            "buyer_name": "Ece Yılmaz",
            "buyer_email": "ece@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert resp.status_code == 201
    qr_payload = str(resp.json()["tickets"][0]["qr_payload"])
    assert verify_qr_payload(qr_payload) is not None

    # İmza son karakterini değiştir
    last_char = "0" if qr_payload[-1] != "0" else "1"
    assert verify_qr_payload(qr_payload[:-1] + last_char) is None

    # Koltuk kodunu değiştir
    parts = qr_payload.split("|")
    tampered_seat = "|".join([parts[0], parts[1], parts[2], "Z9", parts[4]])
    assert verify_qr_payload(tampered_seat) is None

    # Etkinlik kimliğini değiştir
    tampered_event = "|".join([parts[0], parts[1], "999", parts[3], parts[4]])
    assert verify_qr_payload(tampered_event) is None

    # Farklı imza anahtarı veya bozuk biçim reddedilmelidir
    assert verify_qr_payload(qr_payload, signing_key="wrong-key") is None
    assert verify_qr_payload("INVALID-PAYLOAD") is None


def test_idempotency_replay_on_success_creates_no_duplicates(
    client: TestClient,
    db_path: Path,
) -> None:
    """Aynı Idempotency-Key tekrarı birebir aynı 201 yanıtını dönmeli, yeni kayıt açmamalıdır."""
    event_id, _, lock_token = _lock_sample_seats(client, count=2)
    payload = {
        "event_id": event_id,
        "lock_token": lock_token,
        "buyer_name": "Mert Demir",
        "buyer_email": "mert@example.com",
        "scenario": "SUCCESS",
    }
    headers = {"Idempotency-Key": "idem-replay-success-001"}

    first = client.post("/api/checkout", headers=headers, json=payload)
    second = client.post("/api/checkout", headers=headers, json=payload)

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json() == first.json()

    with read_connection(db_path) as conn:
        orders_count = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
        tickets_count = int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
    assert orders_count == 1
    assert tickets_count == 2


def test_idempotency_key_body_mismatch_returns_409(
    client: TestClient,
    db_path: Path,
) -> None:
    """Aynı Idempotency-Key farklı ödeme gövdesiyle tekrar gelirse 409 Conflict dönmelidir."""
    event_id, _, lock_token = _lock_sample_seats(client, count=2)
    base_payload = {
        "event_id": event_id,
        "lock_token": lock_token,
        "buyer_name": "Mert Demir",
        "buyer_email": "mert@example.com",
        "scenario": "SUCCESS",
    }
    headers = {"Idempotency-Key": "idem-mismatch-check-001"}

    first = client.post("/api/checkout", headers=headers, json=base_payload)
    assert first.status_code == 201

    replay = client.post("/api/checkout", headers=headers, json=base_payload)
    assert replay.status_code == 201
    assert replay.json() == first.json()

    mismatched_variants = [
        dict(base_payload, buyer_email="farkli@example.com"),
        dict(base_payload, buyer_name="Farklı Alıcı"),
        dict(base_payload, scenario="TIMEOUT"),
        dict(base_payload, lock_token="baska-kilit-token"),
        dict(base_payload, event_id=event_id + 1),
    ]
    for variant in mismatched_variants:
        conflict = client.post("/api/checkout", headers=headers, json=variant)
        assert conflict.status_code == 409
        assert "Idempotency-Key" in conflict.json()["detail"]

    with read_connection(db_path) as conn:
        order_row = conn.execute(
            "SELECT request_hash FROM orders WHERE idempotency_key = ?",
            ("idem-mismatch-check-001",),
        ).fetchone()
        orders_count = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
        tickets_count = int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
    assert order_row is not None
    assert len(str(order_row["request_hash"])) == 64
    assert orders_count == 1
    assert tickets_count == 2


def test_checkout_validation_and_expired_or_invalid_lock(
    client: TestClient,
    db_path: Path,
) -> None:
    """Eksik başlık ve geçersiz alıcı 422, geçersiz veya süresi dolmuş kilit 409 dönmelidir."""
    event_id, chosen, lock_token = _lock_sample_seats(client, count=1)
    valid_body = {
        "event_id": event_id,
        "lock_token": lock_token,
        "buyer_name": "Selin Arslan",
        "buyer_email": "selin@example.com",
        "scenario": "SUCCESS",
    }

    # Eksik veya yalnızca boşluk içeren Idempotency-Key -> 422
    assert client.post("/api/checkout", json=valid_body).status_code == 422
    assert (
        client.post(
            "/api/checkout",
            headers={"Idempotency-Key": "   "},
            json=valid_body,
        ).status_code
        == 422
    )

    # Geçersiz e-posta ve kısa ad -> 422
    bad_email = dict(valid_body, buyer_email="hatali-eposta")
    bad_name = dict(valid_body, buyer_name="A")
    assert (
        client.post(
            "/api/checkout",
            headers={"Idempotency-Key": "idem-val-1"},
            json=bad_email,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/checkout",
            headers={"Idempotency-Key": "idem-val-2"},
            json=bad_name,
        ).status_code
        == 422
    )

    # Bilinmeyen kilit anahtarı -> 409
    wrong_token = dict(valid_body, lock_token="unknown-token-value")
    assert (
        client.post(
            "/api/checkout",
            headers={"Idempotency-Key": "idem-val-3"},
            json=wrong_token,
        ).status_code
        == 409
    )

    # Süresi dolmuş kilit -> 409 ve koltuk serbest kalmalı
    past_iso = format_utc_iso(utc_now() - timedelta(seconds=5))
    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE seats SET lock_expires_at = ? WHERE id = ?",
            (past_iso, chosen[0]["id"]),
        )

    expired_resp = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-val-4"},
        json=valid_body,
    )
    assert expired_resp.status_code == 409


@pytest.mark.parametrize(
    ("scenario", "expected_status"),
    [
        ("INSUFFICIENT_FUNDS", "FAILED"),
        ("TIMEOUT", "FAILED"),
        ("USER_CANCELLED", "CANCELLED"),
    ],
)
def test_non_success_checkout_scenarios_unlock_and_replay(
    client: TestClient,
    db_path: Path,
    scenario: str,
    expected_status: str,
) -> None:
    """Başarısız veya iptal ödeme 200 dönmeli, koltuğu anında çözmeli ve tekrarlanabilmelidir."""
    event_id, chosen, lock_token = _lock_sample_seats(client, count=2)
    chosen_codes = [seat["seat_code"] for seat in chosen]
    headers = {"Idempotency-Key": f"idem-{scenario.lower()}"}
    payload = {
        "event_id": event_id,
        "lock_token": lock_token,
        "buyer_name": "Kaan Öztürk",
        "buyer_email": "kaan@example.com",
        "scenario": scenario,
    }

    first = client.post("/api/checkout", headers=headers, json=payload)
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == expected_status
    assert body["scenario"] == scenario
    assert body["tickets"] == []
    assert body["released_seat_codes"] == chosen_codes

    # Koltuklar anında AVAILABLE durumuna dönmelidir
    detail = client.get(f"/api/events/{event_id}").json()
    assert detail["locked_seats"] == 0
    assert detail["sold_seats"] == 0
    assert detail["available_seats"] == detail["total_seats"]

    # Aynı Idempotency-Key tekrarı birebir aynı 200 yanıtını dönmelidir
    replay = client.post("/api/checkout", headers=headers, json=payload)
    assert replay.status_code == 200
    assert replay.json() == body

    with read_connection(db_path) as conn:
        orders_count = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
        tickets_count = int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
        payment_releases = conn.execute(
            """
            SELECT seat_code FROM state_transitions
            WHERE from_state = 'LOCKED' AND to_state = 'AVAILABLE' AND actor = 'PAYMENT'
            """
        ).fetchall()
    assert orders_count == 1
    assert tickets_count == 0
    assert len(payment_releases) == 2


def test_tickets_listing_filters_and_svg_download(client: TestClient) -> None:
    """Bilet listesi filtreleri çalışmalı ve SVG QR ucu indirilebilir SVG dönmelidir."""
    event1_id, _, token1 = _lock_sample_seats(client, event_index=0, count=2)
    resp1 = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-list-1"},
        json={
            "event_id": event1_id,
            "lock_token": token1,
            "buyer_name": "Ali Veli",
            "buyer_email": "ali@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert resp1.status_code == 201

    event2_id, _, token2 = _lock_sample_seats(client, event_index=1, count=1)
    resp2 = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-list-2"},
        json={
            "event_id": event2_id,
            "lock_token": token2,
            "buyer_name": "Ayşe Çelik",
            "buyer_email": "ayse@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert resp2.status_code == 201

    all_tickets = client.get("/api/tickets").json()
    assert len(all_tickets) == 3

    event1_tickets = client.get("/api/tickets", params={"event_id": event1_id}).json()
    assert len(event1_tickets) == 2
    assert all(t["event_id"] == event1_id for t in event1_tickets)

    valid_tickets = client.get("/api/tickets", params={"status": "VALID"}).json()
    assert len(valid_tickets) == 3

    sample_code = all_tickets[0]["ticket_code"]
    svg_resp = client.get(f"/api/tickets/{sample_code}/qr.svg")
    assert svg_resp.status_code == 200
    assert svg_resp.headers["content-type"].startswith("image/svg+xml")
    assert svg_resp.headers["content-disposition"] == f'attachment; filename="{sample_code}.svg"'
    assert "<svg" in svg_resp.text

    assert client.get("/api/tickets/QR-0000-NONE/qr.svg").status_code == 404


def test_tickets_pagination_and_optional_qr_svg(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/tickets limit, offset ve include_qr_svg parametrelerini doğru uygulamalıdır."""
    event_id, _, token = _lock_sample_seats(client, event_index=0, count=4)
    checkout_resp = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-pagination-1"},
        json={
            "event_id": event_id,
            "lock_token": token,
            "buyer_name": "Pelin Koç",
            "buyer_email": "pelin@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert checkout_resp.status_code == 201

    render_calls = 0
    real_render = checkout_service.render_qr_svg

    def counting_render(qr_payload: str) -> str:
        nonlocal render_calls
        render_calls += 1
        return real_render(qr_payload)

    monkeypatch.setattr(checkout_service, "render_qr_svg", counting_render)

    # Varsayılan (include_qr_svg=False): SVG üretilmemeli, qr_svg None ve qr_svg_url dolu olmalı
    default_resp = client.get("/api/tickets")
    assert default_resp.status_code == 200
    all_tickets = default_resp.json()
    assert len(all_tickets) == 4
    assert render_calls == 0
    for ticket in all_tickets:
        assert ticket["qr_svg"] is None
        assert ticket["qr_svg_url"] == f"/api/tickets/{ticket['ticket_code']}/qr.svg"

    # limit ve offset sayfalama sırası (en yeniden eskiye) korunmalıdır
    page1 = client.get("/api/tickets", params={"limit": 2, "offset": 0}).json()
    page2 = client.get("/api/tickets", params={"limit": 2, "offset": 2}).json()
    page3 = client.get("/api/tickets", params={"limit": 2, "offset": 4}).json()
    assert [t["id"] for t in page1] == [all_tickets[0]["id"], all_tickets[1]["id"]]
    assert [t["id"] for t in page2] == [all_tickets[2]["id"], all_tickets[3]["id"]]
    assert page3 == []
    assert render_calls == 0

    # include_qr_svg=True istendiğinde yalnızca dönen sayfa için ham SVG XML üretilmelidir
    with_svg = client.get(
        "/api/tickets",
        params={"limit": 2, "offset": 1, "include_qr_svg": True},
    )
    assert with_svg.status_code == 200
    svg_tickets = with_svg.json()
    assert len(svg_tickets) == 2
    assert render_calls == 2
    for ticket in svg_tickets:
        assert isinstance(ticket["qr_svg"], str) and "<svg" in ticket["qr_svg"]
        assert ticket["qr_svg_url"] == f"/api/tickets/{ticket['ticket_code']}/qr.svg"

    # Geçersiz limit ve offset değerleri 422 dönmelidir
    assert client.get("/api/tickets", params={"limit": 0}).status_code == 422
    assert client.get("/api/tickets", params={"limit": 201}).status_code == 422
    assert client.get("/api/tickets", params={"offset": -1}).status_code == 422


def test_cancel_ticket_reopens_seat_drops_revenue_and_allows_repurchase(
    client: TestClient,
    db_path: Path,
) -> None:
    """Bilet iptali koltuğu açmalı, geliri düşürmeli ve aynı koltuk yeniden satılabilmelidir."""
    event_id, chosen, lock_token = _lock_sample_seats(client, event_index=0, count=2)
    buy_resp = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-cancel-buy-1"},
        json={
            "event_id": event_id,
            "lock_token": lock_token,
            "buyer_name": "Burak Şahin",
            "buyer_email": "burak@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert buy_resp.status_code == 201
    tickets = buy_resp.json()["tickets"]
    target_ticket = tickets[0]
    other_ticket = tickets[1]
    target_code = target_ticket["ticket_code"]
    target_seat_id = target_ticket["seat_id"]

    cancel_resp = client.post(f"/api/tickets/{target_code}/cancel")
    assert cancel_resp.status_code == 200
    cancelled = cancel_resp.json()
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["cancelled_at"] is not None

    # Çift iptal 409 dönmelidir
    assert client.post(f"/api/tickets/{target_code}/cancel").status_code == 409
    assert client.post("/api/tickets/QR-9999-MISSING/cancel").status_code == 404

    # Giriş yapılmış bilet iptal edilemez (409)
    with write_transaction(db_path) as conn:
        conn.execute(
            "UPDATE tickets SET status = 'CHECKED_IN' WHERE ticket_code = ?",
            (other_ticket["ticket_code"],),
        )
    assert client.post(f"/api/tickets/{other_ticket['ticket_code']}/cancel").status_code == 409

    # Etkinlik satış ve gelir özetleri güncellenmelidir
    detail = client.get(f"/api/events/{event_id}").json()
    assert detail["sold_seats"] == 1
    assert detail["revenue_tl"] == other_ticket["price"]
    reopened_seat = next(seat for seat in detail["seats"] if seat["id"] == target_seat_id)
    assert reopened_seat["status"] == "AVAILABLE"

    with read_connection(db_path) as conn:
        cancel_log = conn.execute(
            """
            SELECT from_state, to_state, actor, seat_code
            FROM state_transitions
            WHERE ticket_code = ? AND to_state = 'CANCELLED'
            """,
            (target_code,),
        ).fetchone()
    assert cancel_log is not None
    assert cancel_log["from_state"] == "SOLD"
    assert cancel_log["actor"] == "USER"
    assert cancel_log["seat_code"] == target_ticket["seat_code"]

    # İptal edilen koltuk yeniden kilitlenip yeni biletle satın alınabilmelidir
    relock = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [target_seat_id]},
    )
    assert relock.status_code == 201
    repurchase = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": "idem-cancel-repurchase-2"},
        json={
            "event_id": event_id,
            "lock_token": relock.json()["lock_token"],
            "buyer_name": "Zeynep Aydın",
            "buyer_email": "zeynep@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert repurchase.status_code == 201
    new_ticket = repurchase.json()["tickets"][0]
    assert new_ticket["ticket_code"] != target_code
    assert new_ticket["seat_id"] == target_seat_id
    assert new_ticket["status"] == "VALID"
    assert verify_qr_payload(new_ticket["qr_payload"]) is not None
