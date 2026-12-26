"""Kapı doğrulama, denetim günlüğü, canlı metrik, anti-replay ve SSE testleri."""

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.database import read_connection
from backend.main import create_app
from backend.services.gate import verify_gate_qr
from backend.services.sse import EventBroadcaster


def _buy_tickets(
    client: TestClient,
    event_index: int = 0,
    count: int = 2,
    offset: int = 0,
    idem_key: str = "idem-gate-buy-1",
) -> tuple[int, list[dict]]:
    events = client.get("/api/events").json()
    event_id = int(events[event_index]["id"])
    detail = client.get(f"/api/events/{event_id}").json()
    chosen = detail["seats"][offset : offset + count]
    lock_resp = client.post(
        "/api/locks",
        json={"event_id": event_id, "seat_ids": [seat["id"] for seat in chosen]},
    )
    assert lock_resp.status_code == 201
    checkout_resp = client.post(
        "/api/checkout",
        headers={"Idempotency-Key": idem_key},
        json={
            "event_id": event_id,
            "lock_token": lock_resp.json()["lock_token"],
            "buyer_name": "Emre Kurt",
            "buyer_email": "emre@example.com",
            "scenario": "SUCCESS",
        },
    )
    assert checkout_resp.status_code == 201
    return event_id, checkout_resp.json()["tickets"]


def test_gate_four_scenarios_and_unicode_hardening(client: TestClient, db_path: Path) -> None:
    """Kapı doğrulaması dört senaryoyu ve bozuk/Unicode girdileri hatasız işlemelidir."""
    event_id, tickets = _buy_tickets(client, count=2, idem_key="idem-gate-4-scenarios")
    valid_ticket = tickets[0]
    cancel_ticket_item = tickets[1]

    # 1. VALID: ilk okutma girişe izin verir ve CHECKED_IN yapar
    first_scan = client.post("/api/gate/verify", json={"qr_payload": valid_ticket["qr_payload"]})
    assert first_scan.status_code == 200
    first_body = first_scan.json()
    assert first_body["result"] == "VALID"
    assert first_body["valid"] is True
    assert first_body["ticket_code"] == valid_ticket["ticket_code"]
    assert first_body["event_id"] == event_id
    assert first_body["seat_code"] == valid_ticket["seat_code"]
    assert first_body["checked_in_at"] is not None

    # 2. ALREADY_USED: ikinci okutma önceki giriş zamanıyla reddedilir
    second_scan = client.post("/api/gate/verify", json={"qr_payload": valid_ticket["qr_payload"]})
    assert second_scan.status_code == 200
    second_body = second_scan.json()
    assert second_body["result"] == "ALREADY_USED"
    assert second_body["valid"] is False
    assert second_body["previous_checked_in_at"] == first_body["checked_in_at"]

    # 3. INVALID_SIGNATURE: değiştirilmiş imza, farklı koltuk, rastgele metin ve Unicode ²
    qr = str(valid_ticket["qr_payload"])
    parts = qr.split("|")
    tampered_sig = qr[:-1] + ("0" if qr[-1] != "0" else "1")
    swapped_seat = "|".join([parts[0], parts[1], parts[2], "Z9", parts[4]])
    unicode_digit = f"VP1|QR-1000-TR|\u00b2|A1|{'a' * 32}"

    for bad_payload in (tampered_sig, swapped_seat, "SAHTE-QR-KOD", unicode_digit):
        bad_resp = client.post("/api/gate/verify", json={"qr_payload": bad_payload})
        assert bad_resp.status_code == 200
        bad_body = bad_resp.json()
        assert bad_body["result"] == "INVALID_SIGNATURE"
        assert bad_body["valid"] is False

    # 4. CANCELLED: iptal edilmiş bilet reddedilir
    cancel_resp = client.post(f"/api/tickets/{cancel_ticket_item['ticket_code']}/cancel")
    assert cancel_resp.status_code == 200
    cancelled_scan = client.post(
        "/api/gate/verify",
        json={"qr_payload": cancel_ticket_item["qr_payload"]},
    )
    assert cancelled_scan.status_code == 200
    cancelled_body = cancelled_scan.json()
    assert cancelled_body["result"] == "CANCELLED"
    assert cancelled_body["valid"] is False
    assert cancelled_body["cancelled_at"] is not None

    with read_connection(db_path) as conn:
        audit_count = int(conn.execute("SELECT COUNT(*) FROM gate_audit_logs").fetchone()[0])
        gate_transition = conn.execute(
            """
            SELECT from_state, to_state, actor, ticket_code
            FROM state_transitions
            WHERE to_state = 'CHECKED_IN'
            """
        ).fetchone()
    assert audit_count == 7
    assert gate_transition is not None
    assert gate_transition["from_state"] == "SOLD"
    assert gate_transition["actor"] == "GATE"
    assert gate_transition["ticket_code"] == valid_ticket["ticket_code"]


def test_parallel_gate_anti_replay_ten_threads(client: TestClient, db_path: Path) -> None:
    """Aynı geçerli QR 10 iş parçacığından aynı anda okutulunca yalnızca 1 VALID dönmelidir."""
    _, tickets = _buy_tickets(client, count=1, idem_key="idem-gate-race-1")
    qr_payload = str(tickets[0]["qr_payload"])

    workers = 10
    barrier = threading.Barrier(workers)

    def scan_once() -> dict:
        barrier.wait()
        return verify_gate_qr(db_path=db_path, qr_payload=qr_payload)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        outcomes = [future.result() for future in [executor.submit(scan_once) for _ in range(10)]]

    valid_results = [item for item in outcomes if item["result"] == "VALID"]
    used_results = [item for item in outcomes if item["result"] == "ALREADY_USED"]
    assert len(valid_results) == 1
    assert len(used_results) == workers - 1

    winner_time = valid_results[0]["checked_in_at"]
    assert winner_time is not None
    assert all(item["previous_checked_in_at"] == winner_time for item in used_results)


def test_gate_logs_transitions_and_live_operations_metrics(client: TestClient) -> None:
    """Denetim kayıtları, durum geçişleri ve canlı metrikler satış ve iptali yansıtmalıdır."""
    event_id, tickets = _buy_tickets(client, event_index=0, count=3, idem_key="idem-metrics-1")
    t1, t2, t3 = tickets

    # t1 içeri alınır, t1 tekrar okutulur (ALREADY_USED), t2 iptal edilir, sahte QR okutulur
    assert client.post("/api/gate/verify", json={"qr_payload": t1["qr_payload"]}).status_code == 200
    assert client.post("/api/gate/verify", json={"qr_payload": t1["qr_payload"]}).status_code == 200
    assert client.post(f"/api/tickets/{t2['ticket_code']}/cancel").status_code == 200
    assert client.post("/api/gate/verify", json={"qr_payload": "GEÇERSİZ"}).status_code == 200

    # Kapı denetim kayıtları en yeniden eskiye ve filtrelenebilir olmalıdır
    all_logs = client.get("/api/gate/logs").json()
    assert len(all_logs) == 3
    assert [log["result"] for log in all_logs] == ["INVALID_SIGNATURE", "ALREADY_USED", "VALID"]

    valid_only = client.get("/api/gate/logs", params={"result": "VALID"}).json()
    assert len(valid_only) == 1
    assert valid_only[0]["ticket_code"] == t1["ticket_code"]

    event_logs = client.get("/api/gate/logs", params={"event_id": event_id}).json()
    assert len(event_logs) == 2

    # Durum geçiş günlüğü yaşam döngüsünü eksiksiz göstermelidir
    transitions = client.get("/api/operations/transitions", params={"event_id": event_id}).json()
    pairs = {(item["from_state"], item["to_state"]) for item in transitions}
    assert ("AVAILABLE", "LOCKED") in pairs
    assert ("LOCKED", "SOLD") in pairs
    assert ("SOLD", "CHECKED_IN") in pairs
    assert ("SOLD", "CANCELLED") in pairs

    # Canlı operasyon metrikleri (t1 + t3 aktif satılmış, t2 iptal, t1 giriş yapmış)
    metrics = client.get("/api/operations/metrics").json()
    expected_revenue = int(t1["price"]) + int(t3["price"])
    assert metrics["total_events"] == 3
    assert metrics["total_seats"] == 210
    assert metrics["sold_seats"] == 2
    assert metrics["available_seats"] == 208
    assert metrics["locked_seats"] == 0
    assert metrics["checked_in_count"] == 1
    assert metrics["cancelled_tickets_count"] == 1
    assert metrics["total_revenue_tl"] == expected_revenue
    assert metrics["occupancy_rate"] == round((2 / 210) * 100, 1)
    assert metrics["checkin_rate"] == 50.0
    assert metrics["gate_scans_total"] == 3
    assert metrics["gate_valid_count"] == 1
    assert metrics["gate_rejected_count"] == 2
    assert len(metrics["events"]) == 3

    event_metrics = client.get("/api/operations/metrics", params={"event_id": event_id}).json()
    assert event_metrics["total_events"] == 1
    assert event_metrics["sold_seats"] == 2
    assert event_metrics["gate_scans_total"] == 2
    assert event_metrics["events"][0]["event_id"] == event_id
    assert event_metrics["events"][0]["revenue_tl"] == expected_revenue


def test_event_broadcaster_thread_safety_and_close_all() -> None:
    """EventBroadcaster ayrı iş parçacığından güvenli yayın yapmalı ve kapanışta sonlanmalıdır."""

    async def run_broadcaster_check() -> None:
        hub = EventBroadcaster(max_queue_size=2)
        entry = hub.subscribe()
        _, queue = entry

        def publish_from_thread() -> None:
            hub.publish("seats_updated", {"seq": 1})
            hub.publish("seats_updated", {"seq": 2})
            hub.publish("seats_updated", {"seq": 3})

        worker = threading.Thread(target=publish_from_thread)
        worker.start()
        worker.join()
        await asyncio.sleep(0.05)

        # Kuyruk boyutu 2 olduğu için en eski (seq=1) atılıp seq=2 ve seq=3 kalmalıdır
        first = await asyncio.wait_for(queue.get(), timeout=1.0)
        second = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert first is not None and first["seq"] == 2
        assert second is not None and second["seq"] == 3

        hub.close_all()
        sentinel = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert sentinel is None

    asyncio.run(run_broadcaster_check())


def test_sse_stream_delivers_live_events_and_closes_cleanly(db_path: Path) -> None:
    """GET /api/stream bağlı olayı, tüm canlı mutasyon olaylarını ve temiz kapanışı sunmalıdır."""

    async def run_sse_flow() -> None:
        application = create_app(db_path=db_path, expiry_interval=10.0)
        received_events: list[tuple[str, dict]] = []
        connected_ready = asyncio.Event()

        async with application.router.lifespan_context(application):
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as async_client:

                stream_started_headers: dict[bytes, bytes] = {}
                stream_status: list[int] = []
                line_buffer = ""

                async def consume_stream() -> None:
                    nonlocal line_buffer
                    scope = {
                        "type": "http",
                        "asgi": {"version": "3.0"},
                        "http_version": "1.1",
                        "method": "GET",
                        "scheme": "http",
                        "path": "/api/stream",
                        "raw_path": b"/api/stream",
                        "query_string": b"",
                        "headers": [],
                        "client": ("127.0.0.1", 12345),
                        "server": ("testserver", 80),
                    }

                    async def receive() -> dict:
                        await asyncio.sleep(60)
                        return {"type": "http.disconnect"}

                    async def send(message: dict) -> None:
                        nonlocal line_buffer
                        if message["type"] == "http.response.start":
                            stream_status.append(int(message["status"]))
                            for key, val in message.get("headers", []):
                                stream_started_headers[key.lower()] = val
                        elif message["type"] == "http.response.body":
                            chunk = message.get("body", b"").decode("utf-8")
                            line_buffer += chunk
                            while "\n\n" in line_buffer:
                                block, line_buffer = line_buffer.split("\n\n", 1)
                                event_name = "message"
                                data_text = None
                                for raw_line in block.splitlines():
                                    if raw_line.startswith("event: "):
                                        event_name = raw_line.removeprefix("event: ").strip()
                                    elif raw_line.startswith("data: "):
                                        data_text = raw_line.removeprefix("data: ").strip()
                                if data_text is not None:
                                    received_events.append((event_name, json.loads(data_text)))
                                    if event_name == "connected":
                                        connected_ready.set()

                    await application(scope, receive, send)

                stream_task = asyncio.create_task(consume_stream())
                await asyncio.wait_for(connected_ready.wait(), timeout=2.0)
                assert stream_status == [200]
                assert stream_started_headers[b"content-type"].startswith(b"text/event-stream")

                # 1. Kilitleme -> seats_updated
                ev_detail = (await async_client.get("/api/events/1")).json()
                seat_id = ev_detail["seats"][0]["id"]
                lock_resp = await async_client.post(
                    "/api/locks",
                    json={"event_id": 1, "seat_ids": [seat_id]},
                )
                assert lock_resp.status_code == 201
                lock_token = lock_resp.json()["lock_token"]

                # 2. Ödeme + idempotent tekrar (tekrar yeni SSE olayı üretmemelidir)
                checkout_payload = {
                    "event_id": 1,
                    "lock_token": lock_token,
                    "buyer_name": "Caner Ak",
                    "buyer_email": "caner@example.com",
                    "scenario": "SUCCESS",
                }
                buy_resp = await async_client.post(
                    "/api/checkout",
                    headers={"Idempotency-Key": "idem-sse-1"},
                    json=checkout_payload,
                )
                assert buy_resp.status_code == 201
                replay_resp = await async_client.post(
                    "/api/checkout",
                    headers={"Idempotency-Key": "idem-sse-1"},
                    json=checkout_payload,
                )
                assert replay_resp.status_code == 201
                ticket = buy_resp.json()["tickets"][0]

                # 3. Kapı doğrulaması -> gate_scanned + tickets_updated
                gate_resp = await async_client.post(
                    "/api/gate/verify",
                    json={"qr_payload": ticket["qr_payload"]},
                )
                assert gate_resp.status_code == 200

                # 4. Etkinlik oluşturma & silme -> event_created, event_deleted
                created_resp = await async_client.post(
                    "/api/events",
                    json={
                        "title": "SSE Test Etkinliği",
                        "category": "Konser",
                        "venue": "Açık Sahne",
                        "event_date": "2027-08-01T20:00:00",
                        "rows_count": 3,
                        "cols_count": 4,
                        "vip_price": 1500,
                        "standard_price": 1000,
                        "balcony_price": 600,
                    },
                )
                assert created_resp.status_code == 201
                created_id = created_resp.json()["id"]
                assert (await async_client.delete(f"/api/events/{created_id}")).status_code == 200

                # 5. Ayar güncelleme & demo sıfırlama -> settings_updated, demo_reset
                assert (
                    await async_client.patch(
                        "/api/settings/lock-ttl",
                        json={"lock_ttl_seconds": 15},
                    )
                ).status_code == 200
                assert (await async_client.post("/api/demo/reset")).status_code == 200

                await asyncio.sleep(0.1)
                application.state.sse_hub.close_all()
                await asyncio.wait_for(stream_task, timeout=2.0)

        event_names = [name for name, _ in received_events]
        assert event_names[0] == "connected"
        for expected_type in (
            "seats_updated",
            "tickets_updated",
            "gate_scanned",
            "event_created",
            "event_deleted",
            "settings_updated",
            "demo_reset",
        ):
            assert expected_type in event_names

        # İdempotent ödeme tekrarında çift "created" tickets_updated olayı olmamalıdır
        created_ticket_events = [
            payload
            for name, payload in received_events
            if name == "tickets_updated" and payload.get("action") == "created"
        ]
        assert len(created_ticket_events) == 1

    asyncio.run(run_sse_flow())
